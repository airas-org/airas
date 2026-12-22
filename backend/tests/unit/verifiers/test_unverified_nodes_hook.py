"""未検証の節の案内の hook の確かめ。作り物の木を使う。"""

from airas.verification.entrypoints.unverified_nodes_hook import unverified_nodes


def node(name, verdict, reason="", children=()):
    return {
        "name": name,
        "verdict": verdict,
        "reason": reason,
        "children": list(children),
    }


def test_unverified_nodes_lists_only_the_nodes_with_a_reason():
    tree = node(
        "T0",
        "unverified",
        children=[
            node("c1", "true"),
            node(
                "c2",
                "unverified",
                children=[
                    node("R1", "unverified", "定義が無い"),
                    node("R2", "false", "偽"),
                ],
            ),
        ],
    )
    assert unverified_nodes(tree) == ["- R1: 定義が無い"]
