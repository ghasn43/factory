
import simpy, random, numpy as np
from dataclasses import dataclass
from typing import Dict, Any, List, Tuple

# -----------------------------
# Default parameters
# -----------------------------
DEFAULT_PARAMS = {
    "random_seed": 42,
    "sim_hours": 8*5,             # one work week (40h)
    "arrival_mean_min": 12.0,     # mean interarrival time (min)
    "cut_capacity": 2,            # cutting machines
    "asm_capacity": 1,            # assembly machines
    "cut_time_mean_min": 7.5,
    "cut_time_sigma_min": 2.0,
    "asm_time_mean_min": 15.0,
    "asm_time_sigma_min": 3.0,
    "buffer_capacity": 10,        # -1 = infinite buffer
    "cut_mtbf_min": 300.0,        # breakdowns (min between failures)
    "cut_mttr_min": 30.0,         # repair time (min)
    "track_sample_min": 5,        # sample interval for WIP/utilization

    # Labor & shifts
    "labor_pool": 0,              # number of shared workers (0 = disabled)
    "use_shifts": False,          # enable/disable shift schedule
    "shift_start_hour": 8,        # shift start time (hour of day)
    "shift_end_hour": 16,         # shift end time (hour of day)

    # Costing
    "labor_rate_per_hour": 20.0,
    "cut_machine_rate_per_hour": 10.0,
    "asm_machine_rate_per_hour": 12.0,
    "downtime_rate_per_hour": 50.0,
    "cut_energy_kwh_per_hour": 5.0,
    "asm_energy_kwh_per_hour": 8.0,
    "electricity_price_per_kwh": 0.12
}

# -----------------------------
# Utility sampling
# -----------------------------
def sample_lognormal(mean, sigma):
    if mean <= 0 or sigma <= 0:
        return max(0.01, float(mean))
    s2 = np.log(1 + (sigma/mean)**2)
    mu = np.log(mean) - 0.5*s2
    s = np.sqrt(s2)
    return max(0.01, float(np.random.lognormal(mu, s)))

def sample_exponential(mean):
    if mean <= 0:
        return 0.0
    return random.expovariate(1.0 / mean)

# -----------------------------
# Data structures
# -----------------------------
@dataclass
class KPIResults:
    completed_units: int
    throughput_per_hour: float
    avg_flow_time_min: float
    p90_flow_time_min: float
    avg_wip_units: float
    util_cut_pct: float
    util_asm_pct: float
    total_cost: float
    cost_per_unit: float
    cost_breakdown: Dict[str, float]

@dataclass
class SimRunResults:
    params: Dict[str, Any]
    kpis: KPIResults
    flowtimes: List[float]
    wip_series: List[Tuple[float, float]]
    event_log: List[Dict[str, Any]]

# -----------------------------
# Factory model
# -----------------------------
class Factory:
    def __init__(self, env, params: Dict[str, Any]):
        self.env = env
        self.p = params

        # Resources
        self.cutting = simpy.Resource(env, capacity=self.p["cut_capacity"])
        self.assembly = simpy.Resource(env, capacity=self.p["asm_capacity"])
        self.buffer = simpy.Store(
            env, capacity=self.p["buffer_capacity"] if self.p["buffer_capacity"] >= 0 else float("inf")
        )

        # Shared labor pool
        self.labor = None
        if self.p.get("labor_pool", 0) > 0:
            self.labor = simpy.Resource(env, capacity=self.p["labor_pool"])

        # Metrics
        self.completed_times, self.flowtimes, self.wip_series = [], [], []
        self.util_cut_busy = self.util_asm_busy = 0.0
        self.last_ts = 0.0
        self.cut_in_use = self.asm_in_use = 0
        self.event_log = []

        # Breakdown flag
        self.cutting_down = False

    # Shift helpers
    def is_in_shift(self):
        if not self.p.get("use_shifts", False):
            return True
        start = self.p.get("shift_start_hour", 8)
        end = self.p.get("shift_end_hour", 16)
        hour = (self.env.now / 60) % 24
        return start <= hour < end

    def wait_until_shift(self):
        start = self.p.get("shift_start_hour", 8)
        hour = (self.env.now / 60) % 24
        if hour < start:
            return (start - hour) * 60
        else:
            return ((24 - hour) + start) * 60

    # Processes
    def cutting_process(self, job):
        while self.cutting_down:
            yield self.env.timeout(1)
        if not self.is_in_shift():
            yield self.env.timeout(self.wait_until_shift())
        with self.cutting.request() as req:
            yield req
            if self.labor:
                with self.labor.request() as lreq:
                    yield lreq
                    self.cut_in_use += 1
                    t = sample_lognormal(self.p["cut_time_mean_min"], self.p["cut_time_sigma_min"])
                    yield self.env.timeout(t)
                    self.cut_in_use -= 1
            else:
                self.cut_in_use += 1
                t = sample_lognormal(self.p["cut_time_mean_min"], self.p["cut_time_sigma_min"])
                yield self.env.timeout(t)
                self.cut_in_use -= 1
        yield self.buffer.put(job)

    def assembly_process(self, job):
        if not self.is_in_shift():
            yield self.env.timeout(self.wait_until_shift())
        with self.assembly.request() as req:
            yield req
            if self.labor:
                with self.labor.request() as lreq:
                    yield lreq
                    self.asm_in_use += 1
                    t = sample_lognormal(self.p["asm_time_mean_min"], self.p["asm_time_sigma_min"])
                    yield self.env.timeout(t)
                    self.asm_in_use -= 1
            else:
                self.asm_in_use += 1
                t = sample_lognormal(self.p["asm_time_mean_min"], self.p["asm_time_sigma_min"])
                yield self.env.timeout(t)
                self.asm_in_use -= 1

    def breakdowns_cutting(self):
        if self.p["cut_mtbf_min"] <= 0:
            return
        while True:
            ttf = sample_exponential(self.p["cut_mtbf_min"])
            yield self.env.timeout(ttf)
            self.cutting_down = True
            mttr = sample_exponential(self.p["cut_mttr_min"])
            yield self.env.timeout(mttr)
            self.cutting_down = False

    def arrival_generator(self):
        i = 0
        while True:
            i += 1
            job = {"id": i, "start": self.env.now}
            self.env.process(self.job_flow(job))
            inter = sample_exponential(self.p["arrival_mean_min"])
            yield self.env.timeout(inter)

    def job_flow(self, job):
        yield self.env.process(self.cutting_process(job))
        job2 = yield self.buffer.get()
        yield self.env.process(self.assembly_process(job2))
        ctime = self.env.now
        self.completed_times.append(ctime)
        flow = ctime - job["start"]
        self.flowtimes.append(flow)
        self.event_log.append(
            {"job_id": job["id"], "start_min": job["start"], "end_min": ctime, "flow_min": flow}
        )

    def track(self):
        while True:
            dt = self.env.now - self.last_ts
            if dt > 0:
                self.util_cut_busy += self.cut_in_use * dt
                self.util_asm_busy += self.asm_in_use * dt
                wip = len(self.buffer.items) + self.cut_in_use + self.asm_in_use
                self.wip_series.append((self.env.now, wip))
                self.last_ts = self.env.now
            yield self.env.timeout(self.p["track_sample_min"])

# -----------------------------
# Runner
# -----------------------------
def run_once(params: Dict[str, Any]) -> SimRunResults:
    random.seed(params["random_seed"])
    np.random.seed(params["random_seed"])
    env = simpy.Environment()
    f = Factory(env, params)
    env.process(f.arrival_generator())
    env.process(f.track())
    if params.get("cut_mtbf_min", 0) > 0:
        env.process(f.breakdowns_cutting())
    env.run(until=params["sim_hours"] * 60.0)

    sim_minutes = params["sim_hours"] * 60.0
    completed = len(f.completed_times)
    throughput_per_hour = completed / params["sim_hours"]
    avg_flow = float(np.mean(f.flowtimes)) if f.flowtimes else float("nan")
    p90_flow = float(np.percentile(f.flowtimes, 90)) if f.flowtimes else float("nan")
    avg_wip = float(np.mean([w for (_, w) in f.wip_series])) if f.wip_series else float("nan")
    cut_util = ((f.util_cut_busy / sim_minutes) / max(1, params["cut_capacity"])) * 100.0
    asm_util = ((f.util_asm_busy / sim_minutes) / max(1, params["asm_capacity"])) * 100.0

    # Costs
    cut_hours = f.util_cut_busy / 60.0
    asm_hours = f.util_asm_busy / 60.0
    labor_hours = cut_hours + asm_hours if f.labor else 0.0
    downtime_hours = (params["sim_hours"] - cut_hours) if params["cut_mtbf_min"] > 0 else 0.0

    labor_cost = labor_hours * params["labor_rate_per_hour"]
    cut_cost = cut_hours * params["cut_machine_rate_per_hour"]
    asm_cost = asm_hours * params["asm_machine_rate_per_hour"]
    downtime_cost = downtime_hours * params["downtime_rate_per_hour"]
    energy_cost = (cut_hours * params["cut_energy_kwh_per_hour"]
                   + asm_hours * params["asm_energy_kwh_per_hour"]) * params["electricity_price_per_kwh"]

    total_cost = labor_cost + cut_cost + asm_cost + downtime_cost + energy_cost
    cost_per_unit = total_cost / completed if completed > 0 else float("nan")

    breakdown = {
        "Labor": labor_cost,
        "Cutting Machines": cut_cost,
        "Assembly Machines": asm_cost,
        "Downtime": downtime_cost,
        "Energy": energy_cost
    }

    kpis = KPIResults(
        completed, throughput_per_hour, avg_flow, p90_flow, avg_wip,
        cut_util, asm_util, total_cost, cost_per_unit, breakdown
    )
    return SimRunResults(params, kpis, f.flowtimes, f.wip_series, f.event_log)

def run_replications(params: Dict[str, Any], replications: int = 5, seed_base: int = 42):
    results: List[SimRunResults] = []
    for r in range(replications):
        p = dict(params)
        p["random_seed"] = seed_base + r
        results.append(run_once(p))

    def agg(xs): return (float(np.mean(xs)), float(np.std(xs)))

    ths = [x.kpis.throughput_per_hour for x in results]
    flows = [x.kpis.avg_flow_time_min for x in results]
    wips = [x.kpis.avg_wip_units for x in results]
    ucut = [x.kpis.util_cut_pct for x in results]
    uasm = [x.kpis.util_asm_pct for x in results]
    costs = [x.kpis.cost_per_unit for x in results]

    summary = {
        "replications": replications,
        "throughput_per_hour_mean_sd": agg(ths),
        "avg_flow_time_min_mean_sd": agg(flows),
        "avg_wip_units_mean_sd": agg(wips),
        "util_cut_pct_mean_sd": agg(ucut),
        "util_asm_pct_mean_sd": agg(uasm),
        "cost_per_unit_mean_sd": agg(costs),
        "completed_units_per_run": [x.kpis.completed_units for x in results]
    }
    return results, summary
