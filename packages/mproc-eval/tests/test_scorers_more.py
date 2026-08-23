"""M4에서 붙은 채점자들 — text · vlm · 나머지 rule."""

import pytest
from mproc.core import ParsedOutput, Scorer
from mproc.core.testing import make_case, make_response
from mproc.registry import build_scorers
from mproc.scorers import (
    BboxIoU,
    CharErrorRate,
    CountingAccuracy,
    EditSimilarity,
    JsonSchema,
    NumericTolerance,
    RougeL,
    TokenF1,
    WordErrorRate,
)
from mproc.scorers.vlm import iou


def parsed(value):
    return ParsedOutput(ok=True, value=value)


# --------------------------------------------------------------------- rule 추가


async def test_1원_오차는_봐준다():
    """채점 기준을 이렇게 바꾸고 싶어졌을 때 모델을 다시 부르지 않아도 된다."""
    scorer = NumericTolerance(abs_tol=1, key="total")
    case = make_case(expected={"total": 12500})

    assert (await scorer.score(case, parsed({"total": 12501}), make_response())).passed
    assert not (await scorer.score(case, parsed({"total": 12510}), make_response())).passed


async def test_상대_오차():
    scorer = NumericTolerance(rel_tol=0.01)
    case = make_case(expected=10000)
    assert (await scorer.score(case, parsed(10050), make_response())).passed
    assert not (await scorer.score(case, parsed(10200), make_response())).passed


async def test_쉼표가_섞인_숫자도_읽는다():
    r = await NumericTolerance().score(make_case(expected=12500), parsed("12,500"), make_response())
    assert r.passed


async def test_숫자가_아니면_0점():
    r = await NumericTolerance().score(make_case(expected=1), parsed("열두"), make_response())
    assert r.score == 0.0 and "숫자가 아니다" in r.detail["reason"]


async def test_형식만_본다_내용은_보지_않는다():
    """형식은 지키는데 값이 틀린다와 형식부터 무너진다를 구분하기 위해."""
    scorer = JsonSchema(required=["merchant", "total"], types={"total": "int"})
    case = make_case(expected={"merchant": "GS25", "total": 12500})

    ok = await scorer.score(case, parsed({"merchant": "다른곳", "total": 999}), make_response())
    assert ok.passed, "값이 틀려도 형식은 맞다"

    missing = await scorer.score(case, parsed({"merchant": "GS25"}), make_response())
    assert not missing.passed and missing.detail["missing"] == ["total"]

    wrong = await scorer.score(
        case, parsed({"merchant": "GS25", "total": "12500"}), make_response()
    )
    assert not wrong.passed and wrong.detail["wrong_type"] == {"total": "str"}


async def test_pydantic_모델로도_검증한다():
    from pydantic import BaseModel

    class Receipt(BaseModel):
        merchant: str
        total: int

    scorer = JsonSchema(model=Receipt)
    case = make_case()
    assert (await scorer.score(case, parsed({"merchant": "a", "total": 1}), make_response())).passed
    bad = await scorer.score(case, parsed({"merchant": "a"}), make_response())
    assert not bad.passed and bad.detail["error"]


# --------------------------------------------------------------------- text


async def test_글자_유사도():
    case = make_case(expected="GS25 역삼점")
    same = await EditSimilarity().score(case, None, make_response(text="GS25 역삼점"))
    close = await EditSimilarity().score(case, None, make_response(text="GS25 역삼점."))
    far = await EditSimilarity().score(case, None, make_response(text="스타벅스"))

    assert same.score == 1.0
    assert 0.8 < close.score < 1.0
    assert far.score < 0.3


async def test_ROUGE는_순서를_본다():
    """같은 단어를 뒤죽박죽 섞으면 점수가 떨어져야 한다."""
    case = make_case(expected="고양이가 매트 위에 앉았다")
    ordered = await RougeL().score(case, None, make_response(text="고양이가 매트 위에 앉았다"))
    shuffled = await RougeL().score(case, None, make_response(text="앉았다 위에 매트 고양이가"))

    assert ordered.score == 1.0
    assert shuffled.score < ordered.score


async def test_단어_F1은_순서를_보지_않는다():
    case = make_case(expected="고양이 매트 위")
    r = await TokenF1().score(case, None, make_response(text="위 매트 고양이"))
    assert r.score == 1.0


async def test_같은_단어를_반복해_점수를_올릴_수_없다():
    case = make_case(expected="고양이 매트")
    r = await TokenF1().score(case, None, make_response(text="고양이 고양이 고양이 고양이"))
    assert r.score < 0.7


async def test_부분_일치는_부분_점수():
    case = make_case(expected="영수증에서 총액과 날짜를 추출한다")
    r = await RougeL().score(case, None, make_response(text="영수증에서 총액을 추출한다"))
    assert 0.5 < r.score < 1.0
    assert r.detail["lcs"] > 0


# --------------------------------------------------------------------- vlm


async def test_글자_인식_오류율():
    """낮을수록 좋은 지표라 점수는 뒤집어 담는다 — 집계와 게이트가 높을수록 좋다를 가정한다."""
    case = make_case(expected="GS25 역삼점 12500원")
    perfect = await CharErrorRate().score(case, None, make_response(text="GS25 역삼점 12500원"))
    typo = await CharErrorRate().score(case, None, make_response(text="GS25 역삼점 12S00원"))

    assert perfect.score == 1.0 and perfect.detail["cer"] == 0.0
    assert typo.detail["cer"] > 0
    assert typo.score == pytest.approx(1 - typo.detail["cer"])


async def test_CER_임계값은_오류율_기준이다():
    case = make_case(expected="가" * 100)
    actual = make_response(text="가" * 97 + "나나나")
    r = await CharErrorRate(threshold=0.05).score(case, None, actual)
    assert r.detail["cer"] == pytest.approx(0.03)
    assert r.passed


async def test_단어_오류율():
    case = make_case(expected="총액은 만 이천 오백원 입니다")
    r = await WordErrorRate().score(case, None, make_response(text="총액은 만 이천 오백원 이다"))
    assert 0 < r.detail["wer"] < 0.5


async def test_상자_겹침():
    assert iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0
    assert iou([0, 0, 10, 10], [20, 20, 30, 30]) == 0.0
    assert iou([0, 0, 10, 10], [5, 0, 15, 10]) == pytest.approx(1 / 3)


async def test_좌표_순서가_뒤집혀도_같은_상자다():
    assert iou([10, 10, 0, 0], [0, 0, 10, 10]) == 1.0


async def test_여러_상자를_짝지어_평균한다():
    case = make_case(expected={"boxes": [[0, 0, 10, 10], [20, 20, 30, 30]]})
    r = await BboxIoU(key="boxes").score(
        case, parsed({"boxes": [[20, 20, 30, 30], [0, 0, 10, 10]]}), make_response()
    )
    assert r.score == 1.0, "순서가 달라도 짝을 찾는다"
    assert r.detail["expected_boxes"] == 2


async def test_상자를_덜_찾으면_점수가_깎인다():
    case = make_case(expected={"boxes": [[0, 0, 10, 10], [20, 20, 30, 30]]})
    r = await BboxIoU(key="boxes").score(case, parsed({"boxes": [[0, 0, 10, 10]]}), make_response())
    assert r.score == 0.5


async def test_개수_세기():
    case = make_case(expected={"count": 7})
    exact = await CountingAccuracy(key="count").score(case, parsed({"count": 7}), make_response())
    off = await CountingAccuracy(key="count").score(case, parsed({"count": 8}), make_response())
    lenient = await CountingAccuracy(key="count", tolerance=1).score(
        case, parsed({"count": 8}), make_response()
    )

    assert exact.passed and not off.passed and lenient.passed
    assert off.detail["off_by"] == 1


async def test_목록을_주면_개수가_답이다():
    case = make_case(expected={"items": 3})
    r = await CountingAccuracy(key="items").score(
        case, parsed({"items": ["a", "b", "c"]}), make_response()
    )
    assert r.passed


# --------------------------------------------------------------------- 공통


async def test_모두_프로토콜을_만족한다():
    for scorer in (
        NumericTolerance(), JsonSchema(), EditSimilarity(), RougeL(), TokenF1(),
        CharErrorRate(), WordErrorRate(), BboxIoU(), CountingAccuracy(),
    ):
        assert isinstance(scorer, Scorer)


def test_설정_파일에서_이름으로_부른다():
    names = ["numeric_tolerance", "rouge_l", "cer", "bbox_iou", "counting", "json_schema"]
    built = build_scorers(names)
    assert len(built) == len(names)
    assert build_scorers([{"type": "numeric_tolerance", "abs_tol": 1}])[0].abs_tol == 1


async def test_파싱_실패는_전부_0점이다():
    failed = ParsedOutput(ok=False, error="깨진 JSON")
    case = make_case(expected={"total": 1})
    for scorer in (NumericTolerance(), JsonSchema(), BboxIoU(), CountingAccuracy()):
        r = await scorer.score(case, failed, make_response())
        assert r.score == 0.0 and r.passed is False
