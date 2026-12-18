from itertools import permutations
import unittest
import workplan


def task(tid, writes, deps=None, resources=None, playbook=None):
    item = {'id': tid, 'title': tid, 'depends_on': deps or [], 'writes': writes, 'resources': resources or []}
    if playbook is not None:
        item['playbook'] = playbook
    return item


def plan(*tasks):
    return {'version': 1, 'base': 'a'*40, 'tasks': list(tasks)}


class PlanTests(unittest.TestCase):
    def test_independent(self):
        self.assertEqual(workplan.validate(plan(task('a', ['src/a']), task('b', ['src/b']))), [])

    def test_overlap(self):
        self.assertTrue(workplan.validate(plan(task('a', ['src']), task('b', ['src/b']))))

    def test_transitive(self):
        self.assertEqual(workplan.validate(plan(task('a', ['src']), task('b', ['docs'], ['a']), task('c', ['src/b'], ['b']))), [])

    def test_shared_resource(self):
        self.assertTrue(workplan.validate(plan(task('a', [], resources=['schema']), task('b', [], resources=['schema']))))

    def test_glob_is_not_a_literal_scope(self):
        with self.assertRaises(ValueError):
            workplan.validate(plan(task('a', ['src/**']), task('b', ['src/app'])))

    def test_all_four_task_graphs(self):
        # Independent reachability reference using the Floyd-Warshall algorithm.
        nodes = range(4)
        edges = list(permutations(nodes, 2))
        for mask in range(1 << len(edges)):
            reach = {edge for i, edge in enumerate(edges) if mask & (1 << i)}
            tasks = [task(str(a), ['shared'], [str(b) for b in nodes if (a, b) in reach])
                     for a in nodes]
            for k in nodes:
                reach.update((i, j) for i in nodes for j in nodes
                             if (i, k) in reach and (k, j) in reach)
            if any(i == j for i, j in reach):
                with self.assertRaisesRegex(ValueError, 'Dependency cycle', msg=mask):
                    workplan.validate(plan(*tasks))
            else:
                expected = {f'{a} / {b}' for a, b in edges
                            if a < b and (a, b) not in reach and (b, a) not in reach}
                conflicts = workplan.validate(plan(*tasks))
                self.assertEqual({c.split(':')[0] for c in conflicts}, expected, mask)

    def test_long_reverse_chain(self):
        tasks = [task(str(i), [], [str(i-1)] if i else []) for i in reversed(range(1050))]
        self.assertEqual(workplan.validate(plan(*tasks)), [])

    def test_limit_dense_diagnostics(self):
        tasks = [task(str(i), ['src']) for i in range(100)]
        conflicts = workplan.validate(plan(*tasks))
        self.assertLess(len(conflicts), 4950)
        self.assertIn('limited', conflicts[-1])

    def test_oversized_graph(self):
        with self.assertRaisesRegex(ValueError, '2048'):
            workplan.validate(plan(*(task(str(i), []) for i in range(2049))))

    def test_cycle(self):
        with self.assertRaises(ValueError):
            workplan.validate(plan(task('a', [], ['b']), task('b', [], ['a'])))

    def test_unknown_dependency(self):
        with self.assertRaises(ValueError):
            workplan.validate(plan(task('a', [], ['b'])))

    def test_unsafe_path(self):
        with self.assertRaises(ValueError):
            workplan.validate(plan(task('a', ['../src'])))

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            workplan.validate(plan(task('a', []), task('a', [])))

    def test_optional_playbook_identifier(self):
        self.assertEqual(workplan.validate(plan(task('a', [], playbook='bug-fix'))), [])
        with self.assertRaises(ValueError):
            workplan.validate(plan(task('a', [], playbook='bad playbook')))
