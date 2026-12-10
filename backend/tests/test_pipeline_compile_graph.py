from types import SimpleNamespace

from app.services.execution_graph import build_graph
from app.services.pipeline_compile_check import compile_check


class Operator:
    def run(self, storage, input_key="text", output_key="output"):
        raise AssertionError("compile must not execute operators")


def check(operators, edges, params):
    config = {"operators": [{"id": node, "name": "Operator"} for node in operators], "edges": edges}
    graph = build_graph(config)
    run_op = [(Operator(), param, "Operator", node) for node, param in zip(operators, params)]
    storage = SimpleNamespace(get_keys_from_dataframe=lambda: ["id", "text"])
    return compile_check(run_op, storage, graph=graph)


def test_rejects_field_produced_only_by_unconnected_sibling():
    result = check(["producer", "consumer"], [], [
        {"input_key": "text", "output_key": "caption"}, {"input_key": "caption"},
    ])
    assert not result["ok"]
    assert result["errors"][0]["node_id"] == "consumer"


def test_accepts_renamed_merge_field_and_omitted_defaults():
    result = check(["merge", "left", "right"], [
        {"source": "left", "target": "merge"}, {"source": "right", "target": "merge"},
    ], [{"input_key": "output__right"}, {}, {}])
    assert result["ok"], result
