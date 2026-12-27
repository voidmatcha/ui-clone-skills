"""A truncated DOM prefix cannot establish reveal counterpart uniqueness."""

import json
import re
from unittest.mock import MagicMock

from ui_clone.fast import qa_reveal, qa_reveal_match, qa_reveal_traversal


def inventory_qa(rows: list[dict[str, object]]) -> MagicMock:
    qa = MagicMock()

    def evaluate(_session: str, script: str) -> str:
        match = re.search(r"const MAX = (\d+);", script)
        return json.dumps(rows[:int(match[1])]) if match else "true"

    qa._eval_text.side_effect = evaluate
    qa._unwrap_eval_json.side_effect = json.loads
    return qa


def test_late_counterpart_is_collected_after_initial_prefix() -> None:
    rows = [{"idx": index, "text": f"earlier {index}"} for index in range(800)]
    rows.append({"idx": 800, "text": "footer control"})
    qa = inventory_qa(rows)
    candidates, limit, complete = qa_reveal_traversal._candidate_inventory(
        "impl", qa, qa_reveal._text_candidates_js, qa_reveal._TEXT_CLEANUP_JS, 800,
    )
    assert complete and limit == 1600
    assert candidates == rows
    assert qa_reveal_match.match_reveal_by_text([{"idx": 0, "text": "footer control"}], candidates) == {0: 800}
    assert qa._eval_text.call_args_list[1].args == ("impl", qa_reveal._TEXT_CLEANUP_JS)


def test_late_duplicate_prevents_false_unique_match() -> None:
    rows = [{"idx": index, "text": f"earlier {index}"} for index in range(800)]
    rows[0]["text"] = "duplicate"
    rows.append({"idx": 800, "text": "duplicate"})
    candidates, _, complete = qa_reveal_traversal._candidate_inventory(
        "impl", inventory_qa(rows), qa_reveal._text_candidates_js, qa_reveal._TEXT_CLEANUP_JS, 800,
    )
    assert complete and candidates is not None
    assert qa_reveal_match.match_reveal_by_text([{"idx": 0, "text": "duplicate"}], candidates) == {}


def test_inventory_budget_exhaustion_is_explicitly_incomplete() -> None:
    rows = [{"idx": index, "text": str(index)} for index in range(6401)]
    candidates, limit, complete = qa_reveal_traversal._candidate_inventory(
        "impl", inventory_qa(rows), qa_reveal._text_candidates_js, qa_reveal._TEXT_CLEANUP_JS, 800,
    )
    assert not complete and limit == 6400
    assert candidates is not None and len(candidates) == 6400


def test_truncated_reference_fails_closed_before_matching() -> None:
    rows = [{"idx": index, "text": str(index)} for index in range(1921)]
    qa = inventory_qa(rows)
    result = qa_reveal._reveal_trigger_pass("ref", "impl", None, qa)
    assert result["checked"] == 0
    assert "remains truncated at 1920" in result["error"]
    assert all(call.args[0] == "ref" for call in qa._eval_text.call_args_list)


def test_a_long_page_with_over_480_hidden_elements_is_inventoried_whole() -> None:
    rows = [{"idx": index, "text": str(index)} for index in range(904)]
    candidates, limit, complete = qa_reveal_traversal._candidate_inventory(
        "ref", inventory_qa(rows), lambda limit: qa_reveal._reveal_candidates_js([], limit), qa_reveal._REVEAL_CLEANUP_JS,
        qa_reveal.MAX_REVEAL_CANDIDATES, attempts=qa_reveal.REVEAL_INVENTORY_ATTEMPTS,
    )
    assert complete and limit == 960 and candidates == rows
