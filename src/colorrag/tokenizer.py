"""BM25용 토크나이저: 한국어는 Kiwi 형태소, 영어·규격 표기는 소문자 토큰.

규격 값(2.4, 59.94, BT.709, ST 2084, Rec.2020)이 점 기준으로 쪼개지지 않도록
정규식으로 먼저 뽑아 토큰에 더한다.
"""
from __future__ import annotations

import re
from functools import lru_cache

KEEP_TAGS = {"NNG", "NNP", "NNB", "NR", "SL", "SN", "SH", "XR", "VV", "VA"}
SPEC_RE = re.compile(
    r"[A-Za-z]+[.\-]?\d+(?:\.\d+)*"   # BT.709, Rec.2020, ST2084, CM4
    r"|\d+(?:\.\d+)+"                  # 2.4, 59.94, 4.0.2
    r"|\d+\s?(?:nit|bit|비트|fps|fl)", # 1000 nit, 10bit
    re.I,
)


# 형태소 분석기가 잘게 쪼개는 도메인 용어(예: 감마 → 감/마). 문서에 나오는 고유명사·용어만 넣는다.
# 평가셋 정답에서 가져온 단어를 넣지 않는다. 바꾸면 index_version을 올린다.
DOMAIN_WORDS = ["감마", "캘리브레이션", "스트림원", "블루프레임", "루멘포스트", "메자닌",
                "돌비비전", "트림", "레퍼런스", "프로브", "그레이딩", "셋업"]


@lru_cache(maxsize=1)
def _kiwi():
    from kiwipiepy import Kiwi
    kiwi = Kiwi()
    for w in DOMAIN_WORDS:
        kiwi.add_user_word(w, "NNP", 0)
    return kiwi


def tokenize(text: str) -> list[str]:
    toks = [t.form.lower() for t in _kiwi().tokenize(text) if t.tag in KEEP_TAGS]
    seen = set(toks)
    for m in SPEC_RE.finditer(text):
        s = m.group(0).lower().replace(" ", "")
        if s not in seen:   # 형태소 분석기가 이미 같은 토큰을 냈으면 중복으로 넣지 않는다
            toks.append(s)
            seen.add(s)
    return toks
