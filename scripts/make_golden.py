"""골든셋 생성기 (데모용).

**이 파일이 만드는 것은 실제 라벨링 데이터가 아니다.** 파이프라인과 게이트가
현실적인 크기에서 어떻게 동작하는지 보여주기 위한 **픽스처**다. 진짜 골든셋은
사람이 정답을 확인해서 만든다 -- 그 자리를 이 파일이 대신할 수는 없다.

그럼에도 생성기를 저장소에 남기는 이유는 데이터의 출처를 읽을 수 있게 하기
위해서다. 200줄짜리 JSONL만 덜렁 있으면 "이 숫자들이 어디서 왔나"에 답할 수 없다.

    uv run python scripts/make_golden.py

시드가 고정되어 있어 몇 번을 돌려도 같은 파일이 나온다.

## 난이도를 일부러 심는다

전부 맞히는 골든셋은 아무것도 알려주지 않는다. 그래서 **실제 영수증 판독에서
자주 깨지는 세 가지**를 클래스로 넣었다. 각 클래스 안에서도 심한 형태와 약한
형태가 섞여 있다 -- 태그는 범주이지 판정이 아니기 때문이다.

| 태그 | 심한 형태 (모델이 틀린다) | 약한 형태 (맞힌다) |
|---|---|---|
| 흐림 | 총액 끝자리가 `O`로 깨진다 (12500 -> 1250O) | 깨짐 없음 |
| 할인 | `소계 / 할인 / 합계` 3줄 -- 모델이 소계를 답한다 | 합계 한 줄, 할인은 괄호 주석 |
| 날짜형식 | `26/08/19` 슬래시 -- 모델이 그대로 옮긴다 | `2026-08-19 (수)` 요일만 붙는다 |

이 실패들은 가짜 프로바이더의 정규식 규칙이 **자동으로** 만들어 낸다.
어느 케이스를 틀리게 할지 목록으로 박아 넣지 않았다 -- 그러면 텍스트와 무관하게
정답이 정해져 버려서, 프롬프트를 고쳐도 점수가 안 움직이는 가짜 실험이 된다.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

SEED = 20260826
SIZE = 200
OUT = Path(__file__).resolve().parent.parent / "data" / "qa"
VERSION = "v5"

# --------------------------------------------------------------------- 재료

CATEGORIES = {
    "편의점": [
        "GS25 역삼점", "GS25 논현점", "CU 삼성점", "CU 신촌점",
        "이마트24 논현점", "이마트24 성수점", "세븐일레븐 마포", "세븐일레븐 잠실",
    ],
    "카페": [
        "스타벅스 강남R", "스타벅스 여의도", "투썸플레이스 잠실",
        "이디야 서초점", "폴바셋 광화문", "메가커피 건대점",
    ],
    "식당": [
        "본죽 서초점", "김밥천국 홍대점", "한솥도시락 구로",
        "명동교자 본점", "육수당 왕십리", "돈까스클럽 신림",
    ],
    "잡화": ["올리브영 신촌점", "다이소 강남점", "무신사스탠다드 홍대"],
    "마트": ["이마트 은평점", "홈플러스 영등포", "롯데마트 서울역"],
}

ITEMS = {
    "편의점": [("삼각김밥", 1500), ("아메리카노", 2000), ("생수", 900), ("도시락", 4900),
               ("샌드위치", 3500), ("초콜릿", 1200), ("우유", 2400), ("컵라면", 1700),
               ("바나나우유", 1800), ("껌", 1000)],
    "카페": [("아메리카노", 4500), ("카페라떼", 5000), ("케이크", 6500), ("크루아상", 4200),
             ("콜드브루", 5500), ("스콘", 3800)],
    "식당": [("전복죽", 12000), ("참치김밥", 4000), ("라면", 4500), ("만두", 5000),
             ("칼국수", 9000), ("돈까스", 11000), ("김치", 2000), ("공기밥", 1000)],
    "잡화": [("선크림", 18900), ("핸드크림", 8900), ("수건", 3000), ("양말", 2500),
             ("티셔츠", 19800)],
    "마트": [("사과 1kg", 7900), ("돼지고기 500g", 12800), ("계란 30구", 8500),
             ("세제", 6900), ("휴지 30롤", 15900), ("두부", 2200)],
}

DATES = [f"2026-08-{d:02d}" for d in range(10, 25)]
WEEKDAY = "월화수목금토일"

# 난이도 클래스별 건수. (심한 형태 건수, 전체 건수)
PLAN = {
    "흐림": (6, 22),
    "할인": (7, 16),
    "날짜형식": (5, 14),
}


def build() -> list[dict]:
    rng = random.Random(SEED)

    # 어떤 케이스에 어떤 난이도를 줄지 먼저 정한다.
    slots: list[tuple[str, bool]] = []
    for tag, (hard, total) in PLAN.items():
        slots += [(tag, True)] * hard + [(tag, False)] * (total - hard)
    slots += [("", False)] * (SIZE - len(slots))
    rng.shuffle(slots)

    cases = []
    seen: set[str] = set()
    for i, (difficulty, severe) in enumerate(slots):
        # 본문이 완전히 같은 영수증이 두 장 들어가면 그 케이스만 두 배로 세어진다.
        # 200건인 줄 알았는데 실제로는 198건짜리 시험지가 된다. 다시 뽑는다.
        for _ in range(200):
            body, expected, tags = _one(difficulty, severe, rng)
            if body not in seen:
                break
        else:  # pragma: no cover - 재료가 바닥나야 도달한다
            raise RuntimeError("서로 다른 영수증을 더 만들 수 없다 -- 재료를 늘려라")

        seen.add(body)
        cases.append({
            "id": f"receipt_{1000 + i}",
            "inputs": {"receipt": body, "hint": "한국 영수증"},
            "expected": expected,
            "tags": tags,
        })
    return cases


def _one(difficulty: str, severe: bool, rng: random.Random):
    category = rng.choice(list(CATEGORIES))
    merchant = rng.choice(CATEGORIES[category])
    date = rng.choice(DATES)
    # 할인 케이스는 품목을 최소 2개 담는다 -- 소계가 할인액보다 작으면
    # 합계가 음수인 영수증이 나온다(실제로 한 건 나왔다).
    low = 2 if difficulty == "할인" else 1
    picks = rng.sample(ITEMS[category], rng.randint(low, 4))
    subtotal = sum(price for _, price in picks)

    total, tail = _total_lines(subtotal, difficulty, severe, rng)
    lines = [merchant, _date_line(date, difficulty, severe, rng)]
    lines += [f"{name} {price}" for name, price in picks]
    lines += tail

    return (
        "\n".join(lines),
        {"merchant": merchant, "date": date, "total": total},
        [category, f"{len(picks)}품목", difficulty or "선명"],
    )


def _date_line(date: str, difficulty: str, severe: bool, rng: random.Random) -> str:
    if difficulty != "날짜형식":
        return date
    if severe:
        # 26/08/19 -- 모델이 이 표기를 그대로 옮긴다.
        return f"{date[2:4]}/{date[5:7]}/{date[8:10]}"
    return f"{date} ({rng.choice(WEEKDAY)})"


def _total_lines(
    subtotal: int, difficulty: str, severe: bool, rng: random.Random
) -> tuple[int, list[str]]:
    """(정답 총액, 영수증 꼬리 줄들).

    영수증은 스스로 앞뒤가 맞아야 한다 -- 품목 합이 소계이고, 소계에서 할인을 뺀 것이
    합계다. 여기가 어긋나면 골든셋 자체가 틀린 것이고, 그런 데이터로 잰 점수는
    무엇을 재는지 알 수 없다.
    """
    if difficulty == "할인":
        options = [d for d in (500, 1000, 2000) if d * 3 <= subtotal] or [500]
        discount = rng.choice(options)
        total = subtotal - discount
        if severe:
            # 소계가 합계보다 앞에 나온다. 모델이 이걸 총액으로 읽는다.
            return total, [f"소계 {subtotal}", f"할인 -{discount}", f"합계 {total}"]
        return total, [f"합계 {total} (할인 {discount}원 적용)"]

    if difficulty == "흐림" and severe:
        # 인쇄가 번져 끝자리 0이 O로 읽힌다. 모델은 앞자리만 건진다.
        return subtotal, [f"합계 {str(subtotal)[:-1]}O"]

    return subtotal, [f"합계 {subtotal}"]


def main() -> None:
    cases = build()
    assert len({c["id"] for c in cases}) == SIZE

    path = OUT / f"receipt_golden_{VERSION}.jsonl"
    path.write_text(
        "\n".join(json.dumps(c, ensure_ascii=False) for c in cases) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (OUT / f"receipt_golden_{VERSION}.meta.json").write_text(
        json.dumps(
            {
                "name": "receipt_golden",
                "version": VERSION,
                "size": SIZE,
                "note": (
                    "데모용 픽스처. scripts/make_golden.py가 시드 "
                    f"{SEED}로 생성한다. 실제 라벨링 데이터가 아니다. "
                    "버전이 바뀌면 베이스라인 비교를 거부한다(D4)."
                ),
                "created": "2026-08-26",
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )

    counts: dict[str, int] = {}
    for c in cases:
        for tag in c["tags"]:
            counts[tag] = counts.get(tag, 0) + 1
    print(f"{path} — {SIZE}건")
    for tag, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {tag:<8} {n:>4}")


if __name__ == "__main__":
    main()
