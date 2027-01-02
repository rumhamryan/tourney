"""Event-driven, equal-duration table dispatch independent of the desktop UI.

Each event gives running matches one remaining unit. Future schedules are
provisional; only ready matches selected for time zero receive physical tables.
"""

from dataclasses import dataclass, replace
from time import monotonic, time_ns

from ortools.sat.python import cp_model

from bracket_preview import PreviewMatch
from tournament_state import (
    MatchProgress,
    TournamentState,
    ready_matches,
    resolved_outcomes,
    tournament_finished,
    validate_tournament,
)

_SOLVER_TIME_LIMIT = 1.0


@dataclass(frozen=True)
class SchedulingResult:
    """Updated assignments and diagnostics for the modeled remaining tournament."""

    state: TournamentState
    algorithm: str
    solver_status: str | None = None
    makespan_units: int | None = None


@dataclass(frozen=True)
class _Task:
    identifier: str
    duration: int
    predecessors: tuple[str, ...]


def _tasks(state: TournamentState) -> tuple[_Task, ...]:
    outcomes = resolved_outcomes(state)
    finished = tournament_finished(state)
    matches = [
        match
        for match in state.draw.matches
        if match.identifier not in outcomes and not (match.conditional and finished)
    ]
    remaining = {match.identifier for match in matches}
    return tuple(
        _Task(
            match.identifier,
            int(not any(source.empty for source in match.slots)),
            tuple(
                dict.fromkeys(
                    source.match_id for source in match.slots if source.match_id in remaining
                )
            ),
        )
        for match in matches
    )


def _priority(ready: tuple[PreviewMatch, ...], tasks: tuple[_Task, ...]) -> tuple[str, ...]:
    levels = {task.identifier: task.duration for task in tasks}
    for task in reversed(tasks):
        for predecessor in task.predecessors:
            duration = next(item.duration for item in tasks if item.identifier == predecessor)
            levels[predecessor] = max(levels[predecessor], duration + levels[task.identifier])
    return tuple(
        match.identifier for match in sorted(ready, key=lambda match: -levels[match.identifier])
    )


def _make_solver(time_limit: float) -> cp_model.CpSolver:
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.absolute_gap_limit = 0
    solver.parameters.relative_gap_limit = 0
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = 0
    return solver


class _CpSchedule:
    def __init__(self, tasks: tuple[_Task, ...]) -> None:
        self.model = cp_model.CpModel()
        self.horizon = max(1, sum(task.duration for task in tasks))
        self.starts: dict[str, cp_model.IntVar] = {}
        self.ends: dict[str, cp_model.IntVar] = {}
        self.intervals: list[cp_model.IntervalVar] = []
        self.demands: list[int] = []
        self.immediate: dict[str, cp_model.IntVar] = {}
        self._dispatch_count = 0
        for task in tasks:
            self._add_task(task)
        for task in tasks:
            for predecessor in task.predecessors:
                self.model.add(self.starts[task.identifier] >= self.ends[predecessor])

    def _add_task(self, task: _Task) -> None:
        start = self.model.new_int_var(0, self.horizon, f"start_{task.identifier}")
        end = self.model.new_int_var(0, self.horizon, f"end_{task.identifier}")
        self.starts[task.identifier] = start
        self.ends[task.identifier] = end
        self.intervals.append(
            self.model.new_interval_var(start, task.duration, end, task.identifier)
        )
        self.demands.append(task.duration)

    def constrain_dispatch(
        self, active: tuple[str, ...], ready: tuple[str, ...], capacity: int
    ) -> None:
        self.model.add_cumulative(self.intervals, self.demands, capacity)
        active_set = set(active)
        ready_set = set(ready)
        for identifier, start in self.starts.items():
            if identifier in active_set:
                self.model.add(start == 0)
            elif identifier not in ready_set:
                self.model.add(start >= 1)
        self.immediate = {}
        for identifier in ready:
            starts_now = self.model.new_bool_var(f"now_{identifier}")
            self.model.add(self.starts[identifier] == 0).only_enforce_if(starts_now)
            self.model.add(self.starts[identifier] != 0).only_enforce_if(starts_now.Not())
            self.immediate[identifier] = starts_now
        self._dispatch_count = min(len(ready), capacity - len(active))
        self.model.add(sum(self.immediate.values()) == self._dispatch_count)

    def _selected(self, priority: tuple[str, ...], solver: cp_model.CpSolver) -> tuple[str, ...]:
        return tuple(
            identifier for identifier in priority if solver.value(self.starts[identifier]) == 0
        )

    def _break_ties(
        self,
        priority: tuple[str, ...],
        makespan: cp_model.IntVar,
        solver: cp_model.CpSolver,
        *,
        remaining: float,
    ) -> tuple[str, ...]:
        initial = self._selected(priority, solver)
        if (
            len(priority) <= self._dispatch_count
            or initial == priority[: self._dispatch_count]
            or remaining <= 0
        ):
            return initial
        self.model.add(makespan == solver.value(makespan))
        for start in self.starts.values():
            self.model.add_hint(start, solver.value(start))
        count = len(priority)
        weights = tuple(1 << (count - 1 - index) for index in range(count))
        score = sum(
            weight * self.immediate[identifier]
            for weight, identifier in zip(weights, priority, strict=True)
        )
        initial_score = sum(
            weight
            for weight, identifier in zip(weights, priority, strict=True)
            if identifier in initial
        )
        self.model.add(score >= initial_score)
        self.model.maximize(score)
        tie_solver = _make_solver(remaining)
        if tie_solver.solve(self.model) in {cp_model.OPTIMAL, cp_model.FEASIBLE}:
            return self._selected(priority, tie_solver)
        return initial

    def solve(self, priority: tuple[str, ...]) -> tuple[str, tuple[str, ...], int | None]:
        makespan = self.model.new_int_var(0, self.horizon, "makespan")
        self.model.add_max_equality(makespan, list(self.ends.values()))
        self.model.minimize(makespan)
        started = monotonic()
        solver = _make_solver(_SOLVER_TIME_LIMIT)
        status = solver.solve(self.model)
        if status != cp_model.OPTIMAL:
            return solver.status_name(status), (), None
        best_makespan = solver.value(makespan)
        remaining = _SOLVER_TIME_LIMIT - (monotonic() - started)
        selected = self._break_ties(priority, makespan, solver, remaining=remaining)
        return solver.status_name(status), selected, best_makespan


def _solve_cp(
    state: TournamentState, tasks: tuple[_Task, ...], priority: tuple[str, ...]
) -> tuple[str, tuple[str, ...], int | None]:
    problem = _CpSchedule(tasks)
    active = tuple(item.match_id for item in state.progress if item.status == "in_progress")
    problem.constrain_dispatch(active, priority, min(state.table_count, sum(problem.demands)))
    return problem.solve(priority)


def _assign(state: TournamentState, selected: tuple[str, ...]) -> TournamentState:
    occupied = {item.table_number for item in state.progress if item.status == "in_progress"}
    progress = list(state.progress)
    table = 1
    for identifier in selected[: state.table_count - len(occupied)]:
        while table in occupied:
            table += 1
        progress = [item for item in progress if item.match_id != identifier]
        progress.append(
            MatchProgress(
                identifier, "in_progress", table_number=table, started_at_ms=time_ns() // 1_000_000
            )
        )
        occupied.add(table)
    result = replace(
        state, progress=tuple(progress), draw_locked=state.draw_locked or bool(selected)
    )
    validate_tournament(result)
    return result


def schedule_tables(state: TournamentState) -> SchedulingResult:
    """Fill available tables using Hu or a proven CP-SAT plan, with bounded fallback.

    Existing physical assignments are never moved. Invalid snapshots raise
    ValueError; no future match receives an assignment before both players exist.
    """
    validate_tournament(state)
    ready = ready_matches(state)
    tasks = _tasks(state)
    algorithm = "hu" if state.draw.tournament_format == "Single Elimination" else "cp_sat"
    occupied = sum(item.status == "in_progress" for item in state.progress)
    if not ready or occupied == state.table_count:
        return SchedulingResult(state, algorithm)
    selected = _priority(ready, tasks)
    status: str | None = None
    makespan: int | None = None
    if algorithm == "cp_sat":
        status, optimized, makespan = _solve_cp(state, tasks, selected)
        if status == "OPTIMAL":
            selected = optimized
        else:
            algorithm = "critical_path"
    return SchedulingResult(_assign(state, selected), algorithm, status, makespan)
