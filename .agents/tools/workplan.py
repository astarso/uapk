#!/usr/bin/env python3
"""Проверка объявленных зависимостей и пересечения областей записи. Не планировщик и не lock manager."""
import argparse
from graphlib import TopologicalSorter, CycleError
from itertools import combinations
from pathlib import Path
import sys
sys.dont_write_bytecode = True
from verify import keys, identifier, literal_path, strings, require, overlaps, load, SHA, nonempty


def validate(plan):
    keys(plan, 'version base tasks', 'План')
    require(type(plan['version']) is int and plan['version'] == 1, 'Неверная версия')
    require(isinstance(plan['base'], str) and SHA.fullmatch(plan['base']), 'base: полный SHA')
    require(isinstance(plan['tasks'], list) and plan['tasks'], 'Пустой план')
    require(len(plan['tasks']) <= 2048, 'План превышает 2048 задач')
    tasks = {}
    for task in plan['tasks']:
        keys(task, 'id title depends_on writes resources', 'Задача')
        tid = task['id']
        require(identifier(tid) and tid not in tasks and nonempty(task['title']), 'Неверный ID/название задачи')
        strings(task['depends_on'], identifier, tid, empty=True)
        strings(task['writes'], literal_path, f'{tid}: writes (без glob)', empty=True)
        strings(task['resources'], identifier, tid, empty=True)
        tasks[tid] = task
    require(sum(len(t['writes']) + len(t['resources']) for t in tasks.values()) <= 4096,
            'План превышает 4096 объявлений путей и ресурсов')
    for tid, task in tasks.items():
        require(all(dep in tasks and dep != tid for dep in task['depends_on']), f'{tid}: неизвестная зависимость или ссылка на себя')
    ancestors = {}
    graph = {tid: task['depends_on'] for tid, task in tasks.items()}
    try:
        for tid in TopologicalSorter(graph).static_order():
            deps = set(graph[tid])
            for dep in graph[tid]:
                deps.update(ancestors[dep])
            ancestors[tid] = deps
    except CycleError as exc:
        raise ValueError(f'Цикл зависимостей: {exc.args[1]}') from exc
    conflicts = []
    for (a, first), (b, second) in combinations(tasks.items(), 2):
        if a in ancestors[b] or b in ancestors[a]:
            continue
        path = next(((x, y) for x in first['writes'] for y in second['writes'] if overlaps(x, y)), None)
        resources = sorted(set(first['resources']) & set(second['resources']))
        if path or resources:
            conflicts.append(f'{a} / {b}: пример пути={path}, ресурсы={resources}'[:1024])
            if len(conflicts) == 200:
                conflicts.append('Список ограничен первыми 200 конфликтами. Исправьте их и повторите проверку.')
                break
    return conflicts


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('plan', type=Path)
    args = p.parse_args()
    try:
        plan, _ = load(args.plan)
        conflicts = validate(plan)
        for conflict in conflicts:
            print(conflict)
        print('CONFLICT' if conflicts else 'OK: только объявленные области и зависимости')
        return 1 if conflicts else 0
    except (OSError, ValueError, RecursionError) as exc:
        print('BLOCKED:', exc, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
