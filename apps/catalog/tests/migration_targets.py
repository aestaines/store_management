"""Build consistent historical targets without keeping dependent future migrations."""


def historical_targets(graph, versions):
    blocked = set()
    for node in versions:
        for child in graph.node_map[node].children:
            if child.key[0] == node[0]:
                blocked.update(graph.backwards_plan(child.key))
    available = set(graph.nodes) - blocked
    leaves = sorted(node for node in available if not any(
        child.key in available and child.key[0] == node[0]
        for child in graph.node_map[node].children
    ))
    missing = sorted(set(app for app, _ in graph.nodes) - {app for app, _ in leaves})
    return leaves + [(app, None) for app in missing]
