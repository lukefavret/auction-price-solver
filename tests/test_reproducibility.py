"""Seeded board sampling must be reproducible and report its own Monte Carlo error."""
import unittest

import numpy as np

from calculator_live import BoardSearch, monte_carlo_error, sample_board
from calculator_model import state_for

ROOM = 100_000


def sparse_board():
    facts = [dict(scope='全部', kind='件数', value=9)]
    marks = [dict(x=1, y=1, w=2, h=2, q='S'), dict(x=3, y=1, w=1, h=1, q='A'),
             dict(x=4, y=1, w=1, h=2, q='B'), dict(x=5, y=1, w=2, h=1, q='C')]
    return state_for(facts, marks, 6, entry=ROOM, turn=3)


class Recorder(BoardSearch):
    """Keeps every intermediate result that the live overlay could have shown."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.published = []

    def publish(self, *args, **kwargs):
        super().publish(*args, **kwargs)
        self.published.append(self.result)


def run(state, cap=None, job_type=BoardSearch):
    job = job_type(None, float('inf'), max_attempts=cap)
    sample_board(state, job, float('inf'))
    return job


class ReproducibilityTests(unittest.TestCase):
    def test_identical_state_gives_identical_distribution(self):
        state = sparse_board()
        first, second = run(state).result, run(state).result
        self.assertEqual(first.distribution, second.distribution)
        np.testing.assert_array_equal(first.samples[0], second.samples[0])
        np.testing.assert_array_equal(first.samples[1], second.samples[1])
        self.assertEqual((first.attempts, first.stop, first.reproducible),
                         (second.attempts, second.stop, True))

    def test_every_intermediate_estimate_is_reproduced_from_its_attempt_count(self):
        state = sparse_board()
        job = run(state, job_type=Recorder)
        self.assertGreater(len(job.published), 2)
        for shown in job.published[:: max(1, len(job.published)//4)]:
            replayed = run(state, shown.attempts).result
            self.assertEqual(replayed.distribution.mean, shown.distribution.mean)
            self.assertEqual(replayed.draws, shown.draws)
            self.assertEqual(replayed.attempts, shown.attempts)

    def test_intermediate_moves_are_attributable_to_sampling_error(self):
        # The same evidence moves the mean between published batches. Each
        # result carries a layout-clustered error that is not hidden.
        job = run(sparse_board(), job_type=Recorder)
        means = [result.distribution.mean for result in job.published]
        self.assertGreater(max(means)-min(means), 0)
        final = job.result
        self.assertIsNotNone(final.mcse)
        self.assertIsNotNone(final.layout_ess)
        self.assertIn(final.stop, ('converged', 'exhausted'))

    def test_clustered_error_matches_independent_formula(self):
        values = np.array([0., 10., 20., 30.])
        mass = np.ones(4)
        independent = monte_carlo_error(values, mass)
        self.assertAlmostEqual(independent, np.sqrt(np.sum((.25*(values-15))**2)))
        # Two perfectly correlated pairs carry the error of two draws, not four.
        clustered = monte_carlo_error(values, mass, np.array([0, 0, 1, 1]))
        self.assertAlmostEqual(clustered, np.sqrt((.25*(-15-5))**2+(.25*(5+15))**2))
        self.assertGreater(clustered, independent)


if __name__ == '__main__':
    unittest.main()
