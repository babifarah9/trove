#!/usr/bin/env python3
"""Reproducible experiments for two-timescale robust NTN routing.

The simulator implements a simplified Walker-like LEO constellation, time-varying
access/feeder/inter-satellite links, stochastic capacity/delay perturbations, and
four routing strategies:
  1. Snapshot shortest path (SSP)
  2. Nominal time-expanded routing (N-TE)
  3. Robust time-expanded single-path routing (R-TE)
  4. Proposed Time-Expanded Robust Optimization with Verified Execution (TROVE)

A path-based MILP is also used on small batches as an exact benchmark.

All results are synthetic simulation outputs. They are not measurements from an
operational satellite network.
"""
from __future__ import annotations

import argparse
import csv
import heapq
import hashlib
import json
import math
import os
import random
import statistics
import time
import tracemalloc
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
import psutil
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import csr_matrix

C_KM_S = 299792.458
R_EARTH_KM = 6371.0
MU_EARTH_KM3_S2 = 398600.4418

Node = str
Edge = Tuple[Node, Node]
EdgeSlot = Tuple[Node, Node, int]
StateKey = Tuple[Node, int, int]  # node, slot, hop-within-slot


@dataclass(frozen=True)
class Link:
    delay_ms: float
    capacity_mbps: float
    loss_prob: float
    kind: str
    distance_km: float


@dataclass
class Commodity:
    cid: int
    src: Node
    dst: Node
    rate_mbps: float
    max_delay_ms: float
    priority: int = 1


@dataclass
class PathPlan:
    edge_slots: List[EdgeSlot]
    physical_nodes: List[Node]
    predicted_delay_ms: float
    robust_cost: float
    waiting_slots: int
    hops: int

    @property
    def start_slot(self) -> int:
        return self.edge_slots[0][2] if self.edge_slots else -1

    @property
    def end_slot(self) -> int:
        return self.edge_slots[-1][2] if self.edge_slots else -1


@dataclass
class PacketResult:
    algorithm: str
    seed: int
    sigma: float
    eta: float
    satellites: int
    commodities: int
    slot: int
    cid: int
    success: int
    delay_ms: float
    hops: int
    waiting_slots: int
    churn_edges: int
    violation: int
    planning_ms: float
    dispatch_ms: float
    peak_memory_mb: float
    route: str


@dataclass
class RunSummary:
    algorithm: str
    seed: int
    sigma: float
    eta: float
    satellites: int
    commodities: int
    slots: int
    packets: int
    success_rate: float
    violation_rate: float
    mean_delay_ms: float
    p95_delay_ms: float
    mean_churn_edges: float
    mean_planning_ms: float
    p95_planning_ms: float
    mean_dispatch_ms: float
    p99_dispatch_ms: float
    peak_memory_mb: float


class WalkerEnvironment:
    def __init__(
        self,
        satellites: int,
        planes: int,
        devices: int,
        gateways: int,
        slots: int,
        slot_seconds: float,
        altitude_km: float,
        inclination_deg: float,
        min_elevation_deg: float,
        sigma: float,
        seed: int,
    ) -> None:
        if satellites % planes != 0:
            raise ValueError("satellites must be divisible by planes")
        self.satellites = satellites
        self.planes = planes
        self.sats_per_plane = satellites // planes
        self.devices_n = devices
        self.gateways_n = gateways
        self.slots = slots
        self.slot_seconds = slot_seconds
        self.altitude_km = altitude_km
        self.inclination = math.radians(inclination_deg)
        self.min_elevation = math.radians(min_elevation_deg)
        self.sigma = sigma
        self.seed = seed
        self.rng = np.random.default_rng(seed)
        self.py_rng = random.Random(seed)

        self.sat_nodes = [f"S{i}" for i in range(satellites)]
        self.device_nodes = [f"U{i}" for i in range(devices)]
        self.gateway_nodes = [f"G{i}" for i in range(gateways)]
        self.core_node = "C0"
        self.nodes = self.sat_nodes + self.device_nodes + self.gateway_nodes + [self.core_node]

        self.ground_ll = self._ground_locations(devices, gateways)
        self.nominal: Dict[int, Dict[Edge, Link]] = {}
        self.realized: Dict[int, Dict[Edge, Link]] = {}
        self.nominal_adj: Dict[int, Dict[Node, List[Tuple[Node, Link]]]] = {}
        self.realized_adj: Dict[int, Dict[Node, List[Tuple[Node, Link]]]] = {}
        self._build()
        self._build_adjacency()

    def _ground_locations(self, devices: int, gateways: int) -> Dict[Node, Tuple[float, float]]:
        # Fixed, geographically dispersed synthetic endpoints.
        base_devices = [
            (33.89, 35.50),   # Beirut region
            (45.50, -73.57),  # Montreal
            (25.20, 55.27),   # Dubai
            (48.86, 2.35),    # Paris
            (35.68, 139.69),  # Tokyo
            (-33.87, 151.21), # Sydney
            (40.71, -74.01),  # New York
            (1.35, 103.82),   # Singapore
            (-23.55, -46.63), # Sao Paulo
            (37.77, -122.42), # San Francisco
            (51.51, -0.13),   # London
            (28.61, 77.21),   # Delhi
        ]
        base_gateways = [
            (52.0, 5.0),
            (32.0, -110.0),
            (-25.0, 135.0),
            (0.0, 25.0),
        ]
        loc: Dict[Node, Tuple[float, float]] = {}
        for i in range(devices):
            lat, lon = base_devices[i % len(base_devices)]
            loc[f"U{i}"] = (math.radians(lat), math.radians(lon))
        for i in range(gateways):
            lat, lon = base_gateways[i % len(base_gateways)]
            loc[f"G{i}"] = (math.radians(lat), math.radians(lon))
        return loc

    def _sat_pos(self, sat_idx: int, t_seconds: float) -> np.ndarray:
        plane = sat_idx // self.sats_per_plane
        index = sat_idx % self.sats_per_plane
        r = R_EARTH_KM + self.altitude_km
        n = math.sqrt(MU_EARTH_KM3_S2 / (r ** 3))
        raan = 2.0 * math.pi * plane / self.planes
        phase = 2.0 * math.pi * index / self.sats_per_plane + math.pi * plane / max(1, self.satellites)
        u = phase + n * t_seconds
        # Orbital-plane coordinates rotated by inclination then RAAN.
        x1, y1, z1 = r * math.cos(u), r * math.sin(u), 0.0
        x2 = x1
        y2 = y1 * math.cos(self.inclination)
        z2 = y1 * math.sin(self.inclination)
        x = x2 * math.cos(raan) - y2 * math.sin(raan)
        y = x2 * math.sin(raan) + y2 * math.cos(raan)
        return np.array([x, y, z2], dtype=float)

    def _ground_pos(self, node: Node, t_seconds: float) -> np.ndarray:
        lat, lon0 = self.ground_ll[node]
        omega_e = 7.2921159e-5
        lon = lon0 + omega_e * t_seconds
        r = R_EARTH_KM
        return np.array([
            r * math.cos(lat) * math.cos(lon),
            r * math.cos(lat) * math.sin(lon),
            r * math.sin(lat),
        ], dtype=float)

    @staticmethod
    def _elevation(ground: np.ndarray, sat: np.ndarray) -> float:
        los = sat - ground
        los_norm = np.linalg.norm(los)
        if los_norm == 0:
            return -math.pi / 2
        zenith = ground / np.linalg.norm(ground)
        sin_el = float(np.dot(los / los_norm, zenith))
        return math.asin(max(-1.0, min(1.0, sin_el)))

    @staticmethod
    def _isl_visible(a: np.ndarray, b: np.ndarray) -> bool:
        ab = b - a
        denom = float(np.dot(ab, ab))
        if denom == 0:
            return False
        t = -float(np.dot(a, ab)) / denom
        t = min(1.0, max(0.0, t))
        closest = a + t * ab
        return np.linalg.norm(closest) > R_EARTH_KM + 50.0

    def _nominal_link(self, kind: str, distance_km: float, quality: float = 1.0) -> Link:
        propagation = distance_km / C_KM_S * 1000.0
        if kind == "access":
            cap = 75.0 * max(0.15, quality) ** 1.4
            processing = 1.5
            loss = 0.005 + 0.02 * (1.0 - quality)
        elif kind == "feeder":
            cap = 350.0 * max(0.20, quality) ** 1.2
            processing = 1.0
            loss = 0.002 + 0.012 * (1.0 - quality)
        elif kind == "isl":
            cap = 250.0 * max(0.25, quality)
            processing = 0.5
            loss = 0.001 + 0.008 * (1.0 - quality)
        else:  # terrestrial core
            cap = 1000.0
            processing = 2.0
            loss = 0.001
        return Link(propagation + processing, cap, loss, kind, distance_km)

    def _realize_link(self, nominal: Link, slot: int, edge: Edge) -> Optional[Link]:
        # Deterministic per edge/slot stochastic realization for repeatability.
        key = f"{self.seed}|{slot}|{edge[0]}|{edge[1]}".encode("utf-8")
        h = int.from_bytes(hashlib.blake2b(key, digest_size=8).digest(), "little")
        rng = np.random.default_rng(h)
        sigma = self.sigma
        if sigma <= 0:
            return nominal
        kind_factor = 1.35 if nominal.kind == "feeder" else (1.15 if nominal.kind == "access" else 0.75)
        eff = sigma * kind_factor
        outage_p = min(0.35, 0.015 + 0.30 * eff * eff)
        if rng.random() < outage_p:
            return None
        cap_mult = float(np.clip(rng.normal(1.0, eff), 0.20, 1.35))
        delay_mult = float(np.clip(rng.normal(1.0 + 0.15 * eff, 0.35 * eff), 0.85, 1.80))
        loss_add = max(0.0, float(rng.normal(0.35 * eff, 0.25 * eff)))
        return Link(
            delay_ms=nominal.delay_ms * delay_mult,
            capacity_mbps=nominal.capacity_mbps * cap_mult,
            loss_prob=min(0.35, nominal.loss_prob + loss_add),
            kind=nominal.kind,
            distance_km=nominal.distance_km,
        )

    def _build(self) -> None:
        for slot in range(self.slots):
            t = slot * self.slot_seconds
            sat_pos = {s: self._sat_pos(i, t) for i, s in enumerate(self.sat_nodes)}
            nominal_edges: Dict[Edge, Link] = {}

            # Inter-satellite links: connect each satellite to the nearest visible peers,
            # capped at degree four.
            for i, s in enumerate(self.sat_nodes):
                candidates: List[Tuple[float, Node]] = []
                for j, v in enumerate(self.sat_nodes):
                    if i == j:
                        continue
                    a, b = sat_pos[s], sat_pos[v]
                    if not self._isl_visible(a, b):
                        continue
                    dist = float(np.linalg.norm(a - b))
                    if dist <= 13000.0:
                        candidates.append((dist, v))
                candidates.sort()
                for dist, v in candidates[:8]:
                    quality = max(0.25, 1.0 - dist / 12000.0)
                    nominal_edges[(s, v)] = self._nominal_link("isl", dist, quality)

            # Ground access and feeder links.
            for node in self.device_nodes + self.gateway_nodes:
                gp = self._ground_pos(node, t)
                kind = "access" if node.startswith("U") else "feeder"
                visible: List[Tuple[float, Node, float]] = []
                for s in self.sat_nodes:
                    sp = sat_pos[s]
                    elev = self._elevation(gp, sp)
                    if elev >= self.min_elevation:
                        dist = float(np.linalg.norm(gp - sp))
                        visible.append((-elev, s, dist))
                visible.sort()
                max_links = 5 if kind == "access" else 8
                for neg_elev, s, dist in visible[:max_links]:
                    elev = -neg_elev
                    quality = max(0.10, math.sin(elev))
                    link = self._nominal_link(kind, dist, quality)
                    nominal_edges[(node, s)] = link
                    nominal_edges[(s, node)] = link

            # Gateway-to-core connections.
            for g in self.gateway_nodes:
                link = self._nominal_link("core", 1000.0, 1.0)
                nominal_edges[(g, self.core_node)] = link
                nominal_edges[(self.core_node, g)] = link

            self.nominal[slot] = nominal_edges
            realized_edges: Dict[Edge, Link] = {}
            for edge, link in nominal_edges.items():
                rl = self._realize_link(link, slot, edge)
                if rl is not None:
                    realized_edges[edge] = rl
            self.realized[slot] = realized_edges


    def _build_adjacency(self) -> None:
        for slot in range(self.slots):
            na: Dict[Node, List[Tuple[Node, Link]]] = {}
            ra: Dict[Node, List[Tuple[Node, Link]]] = {}
            for (u, v), link in self.nominal[slot].items():
                na.setdefault(u, []).append((v, link))
            for (u, v), link in self.realized[slot].items():
                ra.setdefault(u, []).append((v, link))
            self.nominal_adj[slot] = na
            self.realized_adj[slot] = ra

    def graph(self, slot: int, realized: bool) -> Dict[Edge, Link]:
        return self.realized[slot] if realized else self.nominal[slot]

    def robust_link(self, edge: Edge, slot: int, z: float = 0.75) -> Optional[Link]:
        link = self.nominal[slot].get(edge)
        if link is None:
            return None
        kind_factor = 1.35 if link.kind == "feeder" else (1.15 if link.kind == "access" else 0.75)
        eff = self.sigma * kind_factor
        cap = max(0.0, link.capacity_mbps * (1.0 - z * eff))
        delay = link.delay_ms * (1.0 + z * 0.45 * eff)
        loss = min(0.35, link.loss_prob + z * 0.25 * eff)
        return Link(delay, cap, loss, link.kind, link.distance_km)


class Router:
    def __init__(self, env: WalkerEnvironment, horizon: int, max_hops: int, wait_cost_ms: float = 25.0) -> None:
        self.env = env
        self.horizon = horizon
        self.max_hops = max_hops
        self.wait_cost_ms = wait_cost_ms

    @staticmethod
    def _path_nodes(edge_slots: Sequence[EdgeSlot], src: Node) -> List[Node]:
        nodes = [src]
        for u, v, _ in edge_slots:
            if nodes[-1] != u:
                nodes.append(u)
            nodes.append(v)
        # Remove adjacent duplicates.
        out = [nodes[0]]
        for n in nodes[1:]:
            if n != out[-1]:
                out.append(n)
        return out

    def snapshot_path(
        self,
        commodity: Commodity,
        slot: int,
        residual: Dict[EdgeSlot, float],
        realized: bool = True,
        previous_edges: Optional[set[Edge]] = None,
        eta: float = 0.0,
    ) -> Optional[PathPlan]:
        graph = self.env.graph(slot, realized=realized)
        src, dst = commodity.src, commodity.dst
        pq: List[Tuple[float, Node]] = [(0.0, src)]
        dist = {src: 0.0}
        prev: Dict[Node, Optional[Node]] = {src: None}
        while pq:
            cost, u = heapq.heappop(pq)
            if cost != dist.get(u):
                continue
            if u == dst:
                break
            adj = self.env.realized_adj[slot] if realized else self.env.nominal_adj[slot]
            for b, link in adj.get(u, []):
                a = u
                if residual.get((a, b, slot), link.capacity_mbps) + 1e-9 < commodity.rate_mbps:
                    continue
                churn = eta if previous_edges is not None and (a, b) not in previous_edges else 0.0
                w = link.delay_ms + 75.0 * link.loss_prob + churn
                nd = cost + w
                if nd < dist.get(b, float("inf")):
                    dist[b] = nd
                    prev[b] = u
                    heapq.heappush(pq, (nd, b))
        if dst not in dist:
            return None
        nodes: List[Node] = []
        cur: Optional[Node] = dst
        while cur is not None:
            nodes.append(cur)
            cur = prev[cur]
        nodes.reverse()
        edge_slots = [(nodes[i], nodes[i + 1], slot) for i in range(len(nodes) - 1)]
        delay = sum(graph[(u, v)].delay_ms for u, v, _ in edge_slots)
        return PathPlan(edge_slots, nodes, delay, dist[dst], 0, len(edge_slots))

    def time_expanded_path(
        self,
        commodity: Commodity,
        start_slot: int,
        residual: Dict[EdgeSlot, float],
        robust: bool,
        realized_scoring: bool = False,
        edge_penalty: Optional[Dict[EdgeSlot, float]] = None,
        previous_edges: Optional[set[Edge]] = None,
        eta: float = 0.0,
    ) -> Optional[PathPlan]:
        end_slot = min(self.env.slots - 1, start_slot + self.horizon - 1)
        start: StateKey = (commodity.src, start_slot, 0)
        pq: List[Tuple[float, StateKey]] = [(0.0, start)]
        dist: Dict[StateKey, float] = {start: 0.0}
        prev: Dict[StateKey, Optional[StateKey]] = {start: None}
        prev_edge: Dict[StateKey, Optional[EdgeSlot]] = {start: None}
        best: Optional[StateKey] = None
        best_cost = float("inf")
        edge_penalty = edge_penalty or {}

        while pq:
            cost, state = heapq.heappop(pq)
            if cost != dist.get(state):
                continue
            u, slot, hop = state
            if u == commodity.dst and cost < best_cost:
                best, best_cost = state, cost
            if slot > end_slot:
                continue
            # Communication edges within current control slot.
            if hop < self.max_hops:
                nominal_graph = self.env.nominal[slot]
                realized_graph = self.env.realized[slot]
                for b, nominal in self.env.nominal_adj[slot].get(u, []):
                    a = u
                    link = self.env.robust_link((a, b), slot) if robust else nominal
                    if link is None or link.capacity_mbps + 1e-9 < commodity.rate_mbps:
                        continue
                    # Planning residual uses nominal/robust capacity; execution is checked later.
                    if residual.get((a, b, slot), link.capacity_mbps) + 1e-9 < commodity.rate_mbps:
                        continue
                    score_link = realized_graph.get((a, b)) if realized_scoring else link
                    if score_link is None:
                        continue
                    churn = eta if previous_edges is not None and (a, b) not in previous_edges else 0.0
                    w = score_link.delay_ms + 75.0 * score_link.loss_prob + churn + edge_penalty.get((a, b, slot), 0.0)
                    nxt: StateKey = (b, slot, hop + 1)
                    nd = cost + w
                    if nd < dist.get(nxt, float("inf")):
                        dist[nxt] = nd
                        prev[nxt] = state
                        prev_edge[nxt] = (a, b, slot)
                        heapq.heappush(pq, (nd, nxt))
            # Waiting edge to next control slot.
            if slot < end_slot:
                nxt = (u, slot + 1, 0)
                nd = cost + self.wait_cost_ms
                if nd < dist.get(nxt, float("inf")):
                    dist[nxt] = nd
                    prev[nxt] = state
                    prev_edge[nxt] = None
                    heapq.heappush(pq, (nd, nxt))

        if best is None:
            return None
        states: List[StateKey] = []
        cur: Optional[StateKey] = best
        while cur is not None:
            states.append(cur)
            cur = prev[cur]
        states.reverse()
        edge_slots: List[EdgeSlot] = []
        waiting = 0
        physical_delay = 0.0
        for st in states[1:]:
            es = prev_edge[st]
            if es is None:
                waiting += 1
            else:
                edge_slots.append(es)
                link = self.env.nominal[es[2]].get((es[0], es[1]))
                if link:
                    physical_delay += link.delay_ms
        nodes = self._path_nodes(edge_slots, commodity.src)
        delay = physical_delay + waiting * self.wait_cost_ms
        return PathPlan(edge_slots, nodes, delay, best_cost, waiting, len(edge_slots))

    def candidate_paths(
        self,
        commodity: Commodity,
        start_slot: int,
        residual: Dict[EdgeSlot, float],
        k: int,
        robust: bool,
        previous_edges: Optional[set[Edge]],
        eta: float,
    ) -> List[PathPlan]:
        candidates: List[PathPlan] = []
        penalties: Dict[EdgeSlot, float] = {}
        for _ in range(max(k + 2, 3)):
            p = self.time_expanded_path(
                commodity,
                start_slot,
                residual,
                robust=robust,
                realized_scoring=False,
                edge_penalty=penalties,
                previous_edges=previous_edges,
                eta=eta,
            )
            if p is None:
                break
            signature = tuple(p.edge_slots)
            if all(tuple(q.edge_slots) != signature for q in candidates):
                candidates.append(p)
            for es in p.edge_slots:
                penalties[es] = penalties.get(es, 0.0) + 4.0
            if len(candidates) >= k:
                break
        return candidates


def generate_commodities(env: WalkerEnvironment, count: int, seed: int) -> List[Commodity]:
    rng = random.Random(seed)
    commodities: List[Commodity] = []
    for cid in range(count):
        src, dst = rng.sample(env.device_nodes, 2)
        rate = rng.choice([2.0, 3.0, 5.0, 8.0])
        max_delay = rng.choice([60.0, 80.0, 120.0, 200.0])
        commodities.append(Commodity(cid, src, dst, rate, max_delay, rng.choice([1, 1, 1, 2])))
    return commodities


def init_residual(env: WalkerEnvironment, robust: bool, realized: bool) -> Dict[EdgeSlot, float]:
    residual: Dict[EdgeSlot, float] = {}
    for slot in range(env.slots):
        graph = env.realized[slot] if realized else env.nominal[slot]
        for edge, link in graph.items():
            if robust and not realized:
                rl = env.robust_link(edge, slot)
                if rl is not None:
                    residual[(edge[0], edge[1], slot)] = rl.capacity_mbps
            else:
                residual[(edge[0], edge[1], slot)] = link.capacity_mbps
    return residual


def check_and_reserve(
    env: WalkerEnvironment,
    commodity: Commodity,
    plan: PathPlan,
    residual_realized: Dict[EdgeSlot, float],
) -> Tuple[bool, float, int]:
    delay = plan.waiting_slots * 25.0
    violation = 0
    for u, v, slot in plan.edge_slots:
        link = env.realized[slot].get((u, v))
        if link is None or residual_realized.get((u, v, slot), 0.0) + 1e-9 < commodity.rate_mbps:
            return False, delay, 1
        delay += link.delay_ms
    if delay > commodity.max_delay_ms:
        violation = 1
    # Reserve only after all checks pass.
    for es in plan.edge_slots:
        residual_realized[es] -= commodity.rate_mbps
    return True, delay, violation


def edge_set(plan: Optional[PathPlan]) -> set[Edge]:
    if plan is None:
        return set()
    return {(u, v) for u, v, _ in plan.edge_slots}


def churn_count(previous: set[Edge], current: set[Edge]) -> int:
    if not previous:
        return 0
    return len(previous.symmetric_difference(current))


def score_candidate(
    env: WalkerEnvironment,
    commodity: Commodity,
    plan: PathPlan,
    residual: Dict[EdgeSlot, float],
    previous: set[Edge],
    eta: float,
) -> float:
    score = plan.waiting_slots * 25.0
    current_edges = edge_set(plan)
    score += eta * churn_count(previous, current_edges)
    for u, v, slot in plan.edge_slots:
        link = env.realized[slot].get((u, v))
        if link is None:
            return float("inf")
        if residual.get((u, v, slot), 0.0) + 1e-9 < commodity.rate_mbps:
            return float("inf")
        utilization = commodity.rate_mbps / max(1e-9, residual[(u, v, slot)])
        score += link.delay_ms + 75.0 * link.loss_prob + 12.0 * utilization
    return score


def simulate_algorithm(
    env: WalkerEnvironment,
    commodities: Sequence[Commodity],
    algorithm: str,
    horizon: int,
    max_hops: int,
    k_candidates: int,
    eta: float,
) -> Tuple[List[PacketResult], RunSummary]:
    router = Router(env, horizon=horizon, max_hops=max_hops)
    residual_realized = init_residual(env, robust=False, realized=True)
    residual_plan = init_residual(env, robust=(algorithm in {"R-TE", "TROVE"}), realized=False)
    previous: Dict[int, set[Edge]] = {c.cid: set() for c in commodities}
    results: List[PacketResult] = []
    proc = psutil.Process(os.getpid())
    rss_base = proc.memory_info().rss
    max_rss = rss_base

    for slot in range(env.slots):
        # One packet/burst from each commodity per control slot.
        for c in sorted(commodities, key=lambda x: (-x.priority, x.cid)):
            planning_start = time.perf_counter_ns()
            plan: Optional[PathPlan] = None
            dispatch_ms = 0.0

            if algorithm == "SSP":
                plan = router.snapshot_path(c, slot, residual_realized, realized=True, previous_edges=previous[c.cid], eta=0.0)
            elif algorithm == "N-TE":
                plan = router.time_expanded_path(c, slot, residual_plan, robust=False, previous_edges=previous[c.cid], eta=0.0)
            elif algorithm == "R-TE":
                plan = router.time_expanded_path(c, slot, residual_plan, robust=True, previous_edges=previous[c.cid], eta=eta)
            elif algorithm == "TROVE":
                candidates = router.candidate_paths(c, slot, residual_plan, k_candidates, robust=True, previous_edges=previous[c.cid], eta=eta)
                planning_end = time.perf_counter_ns()
                dispatch_start = time.perf_counter_ns()
                valid_scores = [(score_candidate(env, c, p, residual_realized, previous[c.cid], eta), p) for p in candidates]
                valid_scores = [(s, p) for s, p in valid_scores if math.isfinite(s)]
                if valid_scores:
                    valid_scores.sort(key=lambda x: x[0])
                    plan = valid_scores[0][1]
                dispatch_ms = (time.perf_counter_ns() - dispatch_start) / 1e6
            else:
                raise ValueError(algorithm)

            planning_end = time.perf_counter_ns()
            planning_ms = (planning_end - planning_start) / 1e6 - dispatch_ms
            max_rss = max(max_rss, proc.memory_info().rss)
            peak_mb = max(0.0, (max_rss - rss_base) / 1e6)

            success = False
            delay = 0.0
            violation = 1
            churn = 0
            route_str = ""
            if plan is not None:
                cur_edges = edge_set(plan)
                churn = churn_count(previous[c.cid], cur_edges)
                success, delay, violation = check_and_reserve(env, c, plan, residual_realized)
                route_str = "->".join(plan.physical_nodes)
                if success:
                    previous[c.cid] = cur_edges
                    # Reserve predicted capacity too, mimicking control-plane allocation.
                    for es in plan.edge_slots:
                        if es in residual_plan:
                            residual_plan[es] = max(0.0, residual_plan[es] - c.rate_mbps)

            results.append(PacketResult(
                algorithm=algorithm,
                seed=env.seed,
                sigma=env.sigma,
                eta=eta,
                satellites=env.satellites,
                commodities=len(commodities),
                slot=slot,
                cid=c.cid,
                success=int(success),
                delay_ms=delay,
                hops=plan.hops if plan else 0,
                waiting_slots=plan.waiting_slots if plan else 0,
                churn_edges=churn,
                violation=int(violation),
                planning_ms=max(0.0, planning_ms),
                dispatch_ms=dispatch_ms,
                peak_memory_mb=peak_mb,
                route=route_str,
            ))

    max_peak_mb = max(0.0, (max_rss - rss_base) / 1e6)

    success_delays = [r.delay_ms for r in results if r.success]
    planning = [r.planning_ms for r in results]
    dispatch = [r.dispatch_ms for r in results]
    summary = RunSummary(
        algorithm=algorithm,
        seed=env.seed,
        sigma=env.sigma,
        eta=eta,
        satellites=env.satellites,
        commodities=len(commodities),
        slots=env.slots,
        packets=len(results),
        success_rate=float(np.mean([r.success for r in results])),
        violation_rate=float(np.mean([r.violation for r in results])),
        mean_delay_ms=float(np.mean(success_delays)) if success_delays else float("nan"),
        p95_delay_ms=float(np.quantile(success_delays, 0.95)) if success_delays else float("nan"),
        mean_churn_edges=float(np.mean([r.churn_edges for r in results])),
        mean_planning_ms=float(np.mean(planning)),
        p95_planning_ms=float(np.quantile(planning, 0.95)),
        mean_dispatch_ms=float(np.mean(dispatch)),
        p99_dispatch_ms=float(np.quantile(dispatch, 0.99)),
        peak_memory_mb=max_peak_mb,
    )
    return results, summary


def greedy_candidate_batch(
    env: WalkerEnvironment,
    commodities: Sequence[Commodity],
    candidates: Dict[int, List[PathPlan]],
    previous: Dict[int, set[Edge]],
    eta: float,
    failure_penalty: float = 5000.0,
) -> Dict[str, float]:
    residual = init_residual(env, False, True)
    objective = 0.0
    selected = 0
    dropped = 0
    start = time.perf_counter_ns()
    for c in sorted(commodities, key=lambda x: (-x.priority, x.cid)):
        scored = [(score_candidate(env, c, p, residual, previous[c.cid], eta), p) for p in candidates.get(c.cid, [])]
        scored = [(v, p) for v, p in scored if math.isfinite(v)]
        if not scored:
            objective += failure_penalty
            dropped += 1
            continue
        scored.sort(key=lambda x: x[0])
        val, plan = scored[0]
        objective += val
        selected += 1
        for es in plan.edge_slots:
            residual[es] -= c.rate_mbps
    return {
        "greedy_objective": objective,
        "greedy_runtime_ms": (time.perf_counter_ns() - start) / 1e6,
        "greedy_selected": selected,
        "greedy_dropped": dropped,
    }


def exact_candidate_milp(
    env: WalkerEnvironment,
    commodities: Sequence[Commodity],
    slot: int,
    candidates: Dict[int, List[PathPlan]],
    previous: Dict[int, set[Edge]],
    eta: float,
    failure_penalty: float = 5000.0,
) -> Dict[str, float]:
    """Solve a path-selection MILP for one slot. Returns timing and objective metrics."""
    vars_meta: List[Tuple[int, int, Optional[PathPlan]]] = []
    for c in commodities:
        for p_idx, p in enumerate(candidates.get(c.cid, [])):
            vars_meta.append((c.cid, p_idx, p))
        vars_meta.append((c.cid, -1, None))  # drop/failure variable
    n = len(vars_meta)
    cvec = np.zeros(n)
    integrality = np.ones(n, dtype=int)
    lb = np.zeros(n)
    ub = np.ones(n)

    cid_to_c = {c.cid: c for c in commodities}
    all_residual = init_residual(env, False, True)
    for j, (cid, pidx, p) in enumerate(vars_meta):
        if p is None:
            cvec[j] = failure_penalty
        else:
            cobj = cid_to_c[cid]
            score = score_candidate(env, cobj, p, all_residual, previous[cid], eta)
            cvec[j] = score if math.isfinite(score) else failure_penalty * 2

    rows: List[Dict[int, float]] = []
    lower: List[float] = []
    upper: List[float] = []
    # Exactly one choice per commodity.
    for cobj in commodities:
        row: Dict[int, float] = {}
        for j, (cid, _pidx, _p) in enumerate(vars_meta):
            if cid == cobj.cid:
                row[j] = 1.0
        rows.append(row); lower.append(1.0); upper.append(1.0)
    # Capacity constraints on all edge-slot resources used by candidates.
    resources = sorted({es for _cid, _pidx, p in vars_meta if p for es in p.edge_slots})
    for es in resources:
        cap = env.realized[es[2]].get((es[0], es[1]))
        if cap is None:
            capacity = 0.0
        else:
            capacity = cap.capacity_mbps
        row = {}
        for j, (cid, _pidx, p) in enumerate(vars_meta):
            if p is not None and es in p.edge_slots:
                row[j] = cid_to_c[cid].rate_mbps
        rows.append(row); lower.append(-np.inf); upper.append(capacity)

    data=[]; ri=[]; ci=[]
    for r, row in enumerate(rows):
        for j,val in row.items():
            ri.append(r); ci.append(j); data.append(val)
    A = csr_matrix((data,(ri,ci)), shape=(len(rows),n))
    constraints = LinearConstraint(A, np.array(lower), np.array(upper))
    start = time.perf_counter_ns()
    tracemalloc.start()
    res = milp(c=cvec, integrality=integrality, bounds=Bounds(lb,ub), constraints=constraints,
               options={"time_limit": 30.0, "mip_rel_gap": 1e-6, "presolve": True})
    _cur, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()
    elapsed_ms = (time.perf_counter_ns()-start)/1e6
    selected = 0; dropped = 0
    if res.x is not None:
        for x, meta in zip(res.x, vars_meta):
            if x > 0.5:
                if meta[2] is None: dropped += 1
                else: selected += 1
    return {
        "success": int(bool(res.success)),
        "status": int(res.status),
        "objective": float(res.fun) if res.fun is not None else float("nan"),
        "runtime_ms": elapsed_ms,
        "peak_memory_mb": peak/1e6,
        "variables": n,
        "constraints": len(rows),
        "selected": selected,
        "dropped": dropped,
    }


def summarize_ci(df: pd.DataFrame, group_cols: List[str], metrics: List[str]) -> pd.DataFrame:
    rows=[]
    for key, grp in df.groupby(group_cols, dropna=False):
        if not isinstance(key, tuple): key=(key,)
        row=dict(zip(group_cols,key))
        for m in metrics:
            vals=grp[m].astype(float).to_numpy()
            mean=float(np.nanmean(vals))
            if len(vals)>1:
                se=float(np.nanstd(vals,ddof=1)/math.sqrt(len(vals)))
                ci=1.96*se
            else: ci=0.0
            row[m]=mean; row[m+"_ci95"]=ci
        row["n_runs"]=len(grp)
        rows.append(row)
    return pd.DataFrame(rows)


def run_suite(outdir: Path, seeds: Sequence[int]) -> None:
    outdir.mkdir(parents=True, exist_ok=True)
    packet_rows: List[dict] = []
    summary_rows: List[dict] = []
    milp_rows: List[dict] = []

    # Experiment A: uncertainty sweep.
    for sigma in [0.0, 0.10, 0.20, 0.30]:
        for seed in seeds:
            env = WalkerEnvironment(32,4,6,3,14,30.0,550.0,53.0,0.0,sigma,seed)
            comm = generate_commodities(env, 10, seed+100)
            for alg in ["SSP","N-TE","R-TE","TROVE"]:
                packets, summary = simulate_algorithm(env,comm,alg,horizon=3,max_hops=12,k_candidates=3,eta=4.0)
                packet_rows.extend(asdict(x) for x in packets)
                d=asdict(summary); d["experiment"]="uncertainty"; summary_rows.append(d)

    # Experiment B: churn penalty sweep for the proposed method.
    for eta in [0.0,1.0,2.0,4.0,8.0,16.0]:
        for seed in seeds:
            env = WalkerEnvironment(32,4,6,3,14,30.0,550.0,53.0,0.0,0.20,seed)
            comm = generate_commodities(env,10,seed+100)
            packets, summary = simulate_algorithm(env,comm,"TROVE",horizon=3,max_hops=12,k_candidates=3,eta=eta)
            packet_rows.extend(asdict(x) for x in packets)
            d=asdict(summary); d["experiment"]="eta"; summary_rows.append(d)

    # Experiment C: candidate-set sweep.
    for kval in [1,2,3,5]:
        for seed in seeds:
            env = WalkerEnvironment(32,4,6,3,14,30.0,550.0,53.0,0.0,0.20,seed)
            comm = generate_commodities(env,10,seed+100)
            packets, summary = simulate_algorithm(env,comm,"TROVE",horizon=3,max_hops=12,k_candidates=kval,eta=4.0)
            packet_rows.extend(asdict(x) for x in packets)
            d=asdict(summary); d["experiment"]="candidates"; d["k_candidates"]=kval; summary_rows.append(d)

    # Experiment D: scale/runtime sweep.
    scale_cases=[(8,2,4,2,4,8),(16,4,6,2,6,10),(24,4,6,3,8,12),(32,4,6,3,10,14),(48,6,8,4,12,16)]
    for sats,planes,devices,gws,commodities,slots in scale_cases:
        for seed in seeds[:min(2,len(seeds))]:
            env=WalkerEnvironment(sats,planes,devices,gws,slots,30.0,550.0,53.0,0.0,0.20,seed)
            comm=generate_commodities(env,commodities,seed+100)
            for alg in ["SSP","N-TE","TROVE"]:
                packets, summary=simulate_algorithm(env,comm,alg,horizon=3,max_hops=12,k_candidates=3,eta=4.0)
                packet_rows.extend(asdict(x) for x in packets)
                d=asdict(summary); d["experiment"]="scale"; summary_rows.append(d)

    # Experiment E: exact MILP break-even on one representative slot.
    for commodities_n in [4,8,12,16,20,24,28]:
        for seed in seeds[:min(2,len(seeds))]:
            env=WalkerEnvironment(16,4,6,3,6,30.0,550.0,53.0,0.0,0.15,seed)
            comm=generate_commodities(env,commodities_n,seed+100)
            router=Router(env,horizon=3,max_hops=12)
            residual=init_residual(env,robust=True,realized=False)
            candidates={c.cid:router.candidate_paths(c,0,residual,3,True,set(),4.0) for c in comm}
            previous0={c.cid:set() for c in comm}
            greedy=greedy_candidate_batch(env,comm,candidates,previous0,eta=4.0)
            stats=exact_candidate_milp(env,comm,0,candidates,previous0,eta=4.0)
            stats.update(greedy)
            stats["gap_pct"] = 100.0 * (stats["greedy_objective"] - stats["objective"]) / max(1e-9, abs(stats["objective"])) if math.isfinite(stats["objective"]) else float("nan")
            stats.update({"experiment":"milp_break_even","seed":seed,"commodities":commodities_n,"satellites":16})
            milp_rows.append(stats)

    packets_df=pd.DataFrame(packet_rows)
    summary_df=pd.DataFrame(summary_rows)
    milp_df=pd.DataFrame(milp_rows)
    packets_df.to_csv(outdir/"packet_results.csv",index=False)
    summary_df.to_csv(outdir/"run_summaries.csv",index=False)
    milp_df.to_csv(outdir/"milp_break_even.csv",index=False)

    metrics=["success_rate","violation_rate","mean_delay_ms","p95_delay_ms","mean_churn_edges","mean_planning_ms","p95_planning_ms","mean_dispatch_ms","p99_dispatch_ms","peak_memory_mb"]
    for exp in ["uncertainty","eta","candidates","scale"]:
        sub=summary_df[summary_df.experiment==exp]
        groups={
            "uncertainty":["algorithm","sigma"],
            "eta":["algorithm","eta"],
            "candidates":["algorithm","k_candidates"],
            "scale":["algorithm","satellites","commodities"],
        }[exp]
        summarize_ci(sub,groups,metrics).to_csv(outdir/f"summary_{exp}_ci.csv",index=False)

    # MILP aggregates.
    summarize_ci(milp_df,["commodities"],["runtime_ms","peak_memory_mb","objective","selected","dropped","greedy_runtime_ms","greedy_objective","gap_pct"]).to_csv(outdir/"summary_milp_ci.csv",index=False)

    metadata={
        "note":"Synthetic Walker-like NTN simulation; not operational network measurements.",
        "seeds":list(seeds),
        "generated_utc":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime()),
        "python":os.sys.version,
        "numpy":np.__version__,
        "pandas":pd.__version__,
    }
    (outdir/"metadata.json").write_text(json.dumps(metadata,indent=2),encoding="utf-8")
    print(f"Wrote results to {outdir}")


def main() -> None:
    p=argparse.ArgumentParser()
    p.add_argument("--output-dir",type=Path,default=Path("ntn_experiment_results"))
    p.add_argument("--seeds",type=int,default=10,help="number of integer seeds starting at 1")
    args=p.parse_args()
    run_suite(args.output_dir,list(range(1,args.seeds+1)))


if __name__=="__main__":
    main()
