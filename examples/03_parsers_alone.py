"""parsers 단독 — LLM 출력에서 JSON 뽑기.

    pip install mproc-toolkit
    python examples/03_parsers_alone.py

"JSON만 출력하세요"라고 써도 모델은 인사말을 붙이고 코드블록으로 감싼다.
매번 손으로 처리하면 코드가 지저분해지고, 무엇보다 **얼마나 자주 실패하는지 세지 못한다.**
"""
import sys

if hasattr(sys.stdout, "reconfigure"):
    # 한국어 Windows 콘솔은 cp949다. 출력할 수 없는 글자 하나 때문에
    # 예제가 UnicodeEncodeError로 죽는 일을 막는다.
    sys.stdout.reconfigure(errors="replace")


from mproc.parsers import JsonParser
from pydantic import BaseModel


class Receipt(BaseModel):
    merchant: str
    date: str
    total: int
    items: list[str]


# 실제로 모델이 뱉는 모양들
SAMPLES = {
    "지시를 지킨 응답": '{"merchant": "GS25 역삼점", "date": "2026-08-19", '
                   '"total": 12500, "items": ["삼각김밥", "아메리카노"]}',
    "인사말 + 코드블록": '네, 추출 결과입니다.\n\n```json\n'
                    '{"merchant": "GS25 역삼점", "date": "2026-08-19", '
                    '"total": 12500, "items": ["삼각김밥", "아메리카노"]}\n```\n\n'
                    '추가로 궁금한 점이 있으시면 말씀해 주세요.',
    "마지막 쉼표": '{"merchant": "GS25 역삼점", "date": "2026-08-19", '
                '"total": 12500, "items": ["삼각김밥", "아메리카노",],}',
    "잘린 응답": '```json\n{"merchant": "GS25 역삼점", "date": "2026-08-19", '
              '"total": 12500, "items": ["삼각김밥", "아메리카노"]}',
    "필드 누락": '{"merchant": "GS25 역삼점", "date": "2026-08-19"}',
    "거절": "죄송합니다. 이미지가 흐려 판독할 수 없습니다.",
}


def main() -> None:
    print("[3] parsers 단독 - 지저분한 응답에서 알맹이 꺼내기")
    parser = JsonParser(schema=Receipt)

    ok = 0
    for label, text in SAMPLES.items():
        parsed = parser.parse_text(text)
        if parsed.ok:
            ok += 1
            print(f"   [ok] {label:<16} → 총액 {parsed.value['total']}")
        else:
            print(f"   [--] {label:<16} → {parsed.error[:56]}")

    # 실패도 값이다. 예외를 던지면 500건 중 1건 때문에 실행 전체가 죽는다.
    rate = (len(SAMPLES) - ok) / len(SAMPLES)
    print(f"   파싱 실패율 {rate:.1%} - 이 숫자가 게이트의 판정 항목이 된다")

    assert ok == 4, "앞의 4개는 건져내고, 필드 누락과 거절은 실패로 남아야 한다"
    print("   [ok] toolkit만 설치된 환경에서 동작")


if __name__ == "__main__":
    main()
