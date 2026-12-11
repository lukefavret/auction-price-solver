"""Fit the current board's clue-equivalent groups without blocking capture."""
from dataclasses import dataclass, replace
from threading import Condition, Thread
from time import monotonic
import logging

import numpy as np

from calculator_groups import BoardInfeasible, grouped_price_draws
from calculator_model import (PriceDistribution, bounds, catalog_weights, current_distribution, effective_size,
                              packing_footprint, reference_weight, sample_key, support_warning, tile_indices, with_outlines, weighted_quantiles)
from calculator_trials import board_profiles, catalog_mask, partial_trials, receipt_candidates
from calculator_space import ITEMS


class SearchStopped(Exception):
    pass


@dataclass(frozen=True)
class SearchResult:
    distribution: PriceDistribution | None = None
    band: tuple | None = None
    samples: tuple | None = None
    layouts: int = 0
    draws: int = 0
    red_means: tuple = ()
    default_overruled: bool = False
    infeasible: bool = False
    finished: bool = False
    failed: bool = False
    # Reproducibility and Monte Carlo diagnostics. ``attempts`` is the number
    # of seeded proposal batches behind this result; rerunning the same state
    # with ``max_attempts=attempts`` and no deadline reproduces it exactly
    # when ``reproducible`` is true.
    attempts: int = 0
    stop: str = ''
    reproducible: bool = False
    layout_ess: float | None = None
    mcse: float | None = None
    rejected: tuple = ()
    temper: int = 0
    warning: str = ''
    rough_mean: int | None = None


SAMPLER_SEEDS = dict(board=53073, trials=43081, batches=48)


def hidden_candidates(allowed, pools, facts):
    """Do not propose hidden identities already ruled out by exact counts."""
    possible = allowed.copy()
    for key, _, high in facts:
        scope, kind = key.split('/')
        mask = catalog_mask(scope)
        if mask is None or kind not in ('隐藏件数', '件数'):
            continue
        forced = 0 if kind == '隐藏件数' else sum(all(mask[i] for i in pool) for pool in pools)
        if forced >= high:
            possible &= ~mask
    return tuple(np.flatnonzero(possible).tolist())


def monte_carlo_error(values, mass, clusters=None):
    """Standard error of a self-normalized weighted mean.

    Draws that share a proposed layout are correlated, so the error is
    computed over layout clusters when they are known."""
    values = np.asarray(values, dtype=float)
    mass = np.asarray(mass, dtype=float)
    mass = mass/mass.sum()
    residual = mass*(values-mass@values)
    if clusters is not None:
        residual = np.bincount(np.unique(clusters, return_inverse=True)[1], weights=residual)
    return float(np.sqrt(residual@residual))


class BoardSearch:
    def __init__(self, limits, deadline, observed=None, cases=(), parent=None, max_attempts=None):
        self.cases, self.parent = cases, parent
        self.max_attempts = max_attempts
        self.observed = observed
        self.limits = limits
        self.deadline = deadline
        self.result = SearchResult()
        self.cancelled = False

    def check(self):
        if self.parent:self.parent.check()
        if self.cancelled or monotonic() >= self.deadline:
            raise SearchStopped

    def current(self):
        if not self.result.finished and monotonic() >= self.deadline:
            self.cancelled = True
            self.stopped('deadline')
            self.result = replace(self.result, finished=True)
        return self.result

    def publish(self, values, mass, source, layouts, reds, *, attempts=0, reproducible=False,
                clusters=None, layout_ess=None):
        self.check()
        mass = np.asarray(mass, dtype=float)
        mass /= mass.sum()
        mcse = monte_carlo_error(values, mass, clusters)
        band = tuple(int(round(v/50)*50) for v in weighted_quantiles(values, mass, [.1,.9]))
        dist = current_distribution(values, mass, source)
        means={}
        for n in (0,1,2):
            ix=reds==n
            if ix.any():means[n]=round(float(np.average(values[ix],weights=mass[ix])))
        self.result = SearchResult(dist, band, (values,mass,None), layouts, len(values),
                                   tuple(means.items()), self.result.default_overruled,
                                   attempts=attempts, stop='running', reproducible=reproducible,
                                   layout_ess=layout_ess, mcse=mcse)

    def stopped(self, reason):
        self.result = replace(self.result, stop=reason)


class SamplingSlice:
    def __init__(self, job, deadline):
        self.job, self.deadline = job, deadline
        self.checks = 0

    def check(self):
        self.job.check()
        # Subtotal dynamic programs and layout searches both poll here.
        # Cap work in offline replay without depending on the machine clock.
        self.checks += 1
        if self.checks > 6000 and np.isinf(self.deadline):
            raise TimeoutError
        if monotonic() >= self.deadline:raise TimeoutError


def solve_board(state, job):
    # All conditional estimates share the main job's wall-clock deadline.
    main_end = job.deadline - (min(5., max(0.,job.deadline-monotonic())*.35) if job.cases else 0.)
    try:
        sample_board(state,job,main_end)
    except BoardInfeasible:
        if job.observed is None:raise
        job.result=SearchResult(default_overruled=True)
        sample_board(job.observed,job,main_end)
    means=dict(job.result.red_means)
    missing=[(n,case) for n,case in job.cases if n not in means]
    for index,(n,case) in enumerate(missing):
        job.check()
        now=monotonic()
        end=now+(job.deadline-now)/(len(missing)-index)
        branch=BoardSearch(None,end,parent=job)
        try:sample_board(case,branch,end)
        except BoardInfeasible:means[n]=None
        except SearchStopped:pass
        if branch.result.distribution:means[n]=branch.result.distribution.mean
        job.result=replace(job.result,red_means=tuple(means.items()))


def sample_board(state, job, end):
    space = state.space
    facts = with_outlines(state.facts,space)
    if space.covered_count is not None:
        facts = (*facts, ('全部/件数',space.covered_count,space.covered_count))
    area = bounds(state.tiles,facts,state.rows,space.free_caps,metric='area')
    if not area:raise BoardInfeasible
    floors,widths=packing_footprint(state)
    allowed = np.array(receipt_candidates(facts))
    if any(k=='Z/件数' and hi==0 for k,lo,hi in facts):
        allowed &= np.array([i['q']!='Z' for i in ITEMS])
    pools = tuple(tuple(i for i in tile_indices(t) if allowed[i]) for t in state.tiles)
    if any(not pool for pool in pools):raise BoardInfeasible
    hidden = tuple(np.flatnonzero(allowed).tolist())
    proposal_pool = hidden
    area_hint = None
    fixed_count = next((lo for key,lo,hi in facts if key=='全部/件数' and lo==hi), None)
    if fixed_count and fixed_count > len(pools) and all(w and h for _,_,w,h in space.anchors):
        missing = fixed_count - len(pools)
        area_hint = (space.used + 2*missing, 2*np.sqrt(missing))
    weights = catalog_weights(sample_key(state))
    # Draw a plausible catalog mix per batch. Its average is the room catalog;
    # only picks satisfying the actual observations enter the final histogram.
    concentration = len(weights)*weights/weights.sum()
    rng = np.random.default_rng(SAMPLER_SEEDS['board'])
    temper = 0
    rejected = {}
    def draw_weights(flatten=False):
        proposal = np.maximum(rng.dirichlet(concentration),np.finfo(float).tiny)
        if flatten:
            proposal = np.sqrt(proposal)
            proposal /= proposal.sum()
        return proposal
    has_price = any(key.split('/')[1] in ('每格均价','单件均价','总价') for key,_,_ in facts)
    values, masses, red_counts, layout_masses, clusters = [], [], [], [], []
    control = SamplingSlice(job, min(end-.2,monotonic()+max(.25,min(3.,(end-monotonic())*.35))))
    # Offline replay uses a fixed amount of work, independent of machine speed.
    offline = np.isinf(end)
    if offline:
        control.deadline = end
    cap = getattr(job, 'max_attempts', None)
    for attempt in range(SAMPLER_SEEDS['batches']):
        if cap is not None and attempt >= cap:
            job.stopped('attempt cap')
            return
        if (not temper and values and job.result.distribution is None
                and (attempt >= 24 or control.checks >= 3000)):
            # Restart with flatter catalog weights. Never mix draws from
            # different priors or relax a single observation.
            temper = 1
            proposal_pool = hidden_candidates(allowed, pools, facts)
            values, masses, red_counts, layout_masses, clusters = [], [], [], [], []
        try:
            control.check()
            if area_hint:
                profiles, correction = board_profiles(floors,area,8,rng,widths,area_hint=area_hint)
            else:
                profiles = board_profiles(floors,area,8,rng,widths)
            if not len(profiles):
                raise BoardInfeasible
            trials = partial_trials(space.anchors,pools,proposal_pool,facts,profiles,draw_weights(temper),(),
                                   conditional=True, board_only=True, domain=(floors,widths), history=space.bottom_history, seed=SAMPLER_SEEDS['trials']+attempt,
                                   subtotals=(1,2,0)[attempt%3] if has_price else 0,control=control,adjust_red=True,rejections=rejected)
        except TimeoutError:
            job.stopped('work cap' if offline else 'deadline')
            break
        if trials is None:
            if not job.result.distribution:
                job.result = replace(job.result, attempts=attempt+1, rejected=tuple(rejected.items()),
                                     temper=temper, warning=job.result.warning or 'no accepted draws')
            continue
        totals, batches, mass, reds = trials
        if area_hint:
            mass = mass * correction[batches]
        mass = mass * reference_weight(totals, state.reference)
        valid = np.isfinite(totals) & np.isfinite(mass) & (mass>0)
        if not valid.any():
            rejected['invalid mass'] = rejected.get('invalid mass', 0) + len(mass)
            continue
        red_counts.append(reds[valid])
        values.append(totals[valid])
        masses.append(mass[valid])
        clusters.append(len(layout_masses)+batches[valid])
        layout_masses.extend(np.bincount(batches[valid], weights=mass[valid]))
        m = np.asarray(layout_masses)
        layouts = int(np.count_nonzero(m))
        layout_ess = effective_size(m)
        outcomes, odds = np.concatenate(values), np.concatenate(masses)
        odds /= odds.max()
        warning = support_warning(outcomes, odds, layout_ess)
        if warning:
            job.result = SearchResult(layouts=layouts, draws=len(outcomes), attempts=attempt+1,
                                      layout_ess=layout_ess, rejected=tuple(rejected.items()),
                                      temper=temper, warning=warning,
                                      default_overruled=job.result.default_overruled)
            continue
        job.publish(outcomes,odds,'本盘组合推演',layouts,np.concatenate(red_counts),
                    attempts=attempt+1,reproducible=True,clusters=np.concatenate(clusters),layout_ess=layout_ess)
        job.result = replace(job.result, rejected=tuple(rejected.items()), temper=temper)
        # Once sampling succeeds, spend the remaining budget improving it.
        control.deadline = end-.2
        if layout_ess >= 64:
            job.stopped('converged')
            return
    if job.result.distribution is not None:
        job.result = replace(job.result, rejected=tuple(rejected.items()))
        if job.result.stop == 'running':job.stopped('exhausted')
        return

    # Tight receipts can make random proposals too rare. Find legal group
    # configurations, then sample interchangeable values within each one.
    job.result = replace(job.result, stop=job.result.stop or 'exhausted', rejected=tuple(rejected.items()),
                         temper=temper, warning=job.result.warning or 'no accepted draws')
    scenarios = {}
    profiles = board_profiles(floors,area,12,rng,widths)
    for profile in (profiles[:4] if offline else profiles):
        job.check()
        remaining = end-monotonic()
        if remaining<.35:break
        try:
            draw = grouped_price_draws(space.anchors,pools,hidden,state.rows,facts,draw_weights(),
                                       int(profile.sum()), end if offline else min(end-.15,monotonic()+3.8),rng,(floors,widths),space.bottom_history)
        except BoardInfeasible:
            # Failure inside a visually estimated footprint does not disprove
            # the receipts. Keep the preliminary estimate until new evidence.
            if widths[-1]==0 or floors!=space.right_edges:return
            raise
        if draw is None:continue
        signature, totals, mass, _ = draw
        if signature in scenarios:continue
        valid = np.isfinite(totals) & np.isfinite(mass) & (mass > 0)
        if not valid.any():continue
        odds = mass[valid] * reference_weight(totals[valid], state.reference)
        scenarios[signature] = totals[valid], odds
        outcomes, odds = map(np.concatenate, zip(*scenarios.values()))
        # A feasible grouping is useful as a point estimate, but hundreds
        # of draws from a single configuration do not justify probabilities.
        mean = round(float(np.average(outcomes, weights=odds)))
        job.result = replace(job.result, rough_mean=mean, band=job.limits,
                             stop='fallback', reproducible=False)


class LiveForecast:
    # Leave time for recognition of the next frame and a display refresh.
    def __init__(self, seconds=14):
        self.seconds = seconds
        self.condition = Condition()
        self.state = self.key = self.job = None
        self.closed = False
        self.thread = Thread(target=self.run, name='board-forecast', daemon=True)
        self.thread.start()

    def request(self, state, limits, started, observed=None, cases=()):
        key = state
        if state is not None and getattr(state, 'turn', 0) >= 2 and state.space:
            # Stage changes and the reference high do not alter a late-round proposal.
            space = state.space
            key = (state.entry, state.tiles, state.facts, state.floors, state.rows,
                   state.reference and state.reference[0], space.anchors, space.right_edges,
                   space.free_caps, space.covered_count, packing_footprint(state),space.bottom_history)
        with self.condition:
            if key is not None:key=(key,observed,tuple(n for n,_ in cases))
            if self.key != key:
                if self.job:
                    self.job.cancelled = True
                self.key = key
                self.state = state
                self.job = BoardSearch(limits, started + self.seconds, observed, cases) if state is not None else None
                self.condition.notify()
            return self.job

    def clear(self):
        self.request(None, None, 0)

    def close(self):
        with self.condition:
            if self.job:
                self.job.cancelled = True
            self.closed = True
            self.condition.notify()

    def run(self):
        previous = None
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or self.job is not None and self.job is not previous)
                if self.closed:
                    return
                state, job = self.state, self.job
            previous = job
            failed = False
            try:
                job.check()
                solve_board(state,job)
            except SearchStopped:
                if job.result.stop == 'running':
                    job.stopped('deadline' if monotonic() >= job.deadline else 'superseded')
            except BoardInfeasible:
                job.result = SearchResult(infeasible=True)
            except Exception:
                logging.exception('Current-board forecast failed')
                failed = True
            finally:
                job.result = replace(job.result, finished=True, failed=failed)
