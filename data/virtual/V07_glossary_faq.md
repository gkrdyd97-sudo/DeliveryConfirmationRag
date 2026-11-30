---
doc_id: V07
title: 신입 FAQ·용어집
owner: 루멘포스트 컬러팀
version: 1.2
effective_date: 2026-09-15
fictional: true
---

> ※ 본 문서는 RAG 프로젝트 평가용으로 작성한 **가상 문서**입니다. 루멘포스트(LumenPost)는 실존하지 않습니다.

# 신입 FAQ·용어집

## 1. 용어집 (한국어 ↔ 영어)

| 사내에서 부르는 말 | 정식 용어 | 설명 |
| --- | --- | --- |
| 돌비비전, 디비 | Dolby Vision | 동적 메타데이터를 쓰는 HDR 형식 |
| HDR텐 | HDR10 | 정적 메타데이터(ST 2086, MaxCLL/MaxFALL)를 쓰는 HDR 형식 |
| 피큐 | PQ, SMPTE ST 2084 | HDR 전달 특성. 절대 휘도 기준 |
| 에이치엘지 | HLG (Hybrid Log-Gamma) | 방송용 HDR 전달 특성. 상대 휘도 기준 |
| 피크 휘도, 최대 밝기 | peak luminance | 단위 nit(cd/m²) |
| 니트 | nit, cd/m² | 휘도 단위 |
| 리걸, 비디오 레벨 | legal range, video range, limited range | 10-bit 기준 휘도 64~940 |
| 풀레인지, 데이터 레벨 | full range, data range | 10-bit 기준 0~1023 |
| 색역 | color gamut, primaries | Rec.709, P3, Rec.2020 등 |
| 감마 | gamma, EOTF | SDR 모니터 기준은 BT.1886 |
| 메자닌 | mezzanine file | 배포용 인코딩 전의 고화질 납품 파일 |
| 트림 패스 | trim pass | HDR 그레이드를 바탕으로 SDR 등 다른 출력을 조정하는 작업 |
| 맥스씨엘엘 | MaxCLL | 전체 영상에서 가장 밝은 픽셀의 휘도 |
| 맥스폴 | MaxFALL | 프레임 평균 휘도 중 최댓값 |
| 디씨피 | DCP (Digital Cinema Package) | 극장 상영용 패키지 |
| 아이엠에프 | IMF (Interoperable Master Format) | OTT 납품용 마스터 패키지 형식 |
| 캘 | calibration | 모니터를 목표값에 맞추는 작업 |
| 프로브 | probe, colorimeter / spectroradiometer | 모니터 측정 장비 |
| 셋업 기록지 | setup sheet | 프로젝트 셋업 내용을 남기는 사내 양식 |

## 2. 자주 묻는 질문

### 2.1 감마는 무조건 2.4로 하면 되나요?
아니요. 용도와 고객사마다 다릅니다. 먼저 어느 고객사의 어떤 용도인지 확인하고, 해당 고객사 납품 규정을 보세요. 프로젝트 셋업 SOP(V01) 4장 표에 고객사별 기본값이 정리되어 있습니다.

### 2.2 HDR이면 다 돌비비전인가요?
아니요. HDR10, Dolby Vision, HLG는 서로 다른 형식입니다. 고객사가 어떤 형식을 받는지는 고객사 규정에 따라 다릅니다.

### 2.3 고객사 규정과 사내 QC 기준이 다르면 어느 쪽을 따르나요?
기본은 고객사 규정이지만, 레벨 범위처럼 사내 QC 기준이 더 엄격한 항목이 있습니다. 내부 QC 문서(V03)를 확인하세요.

### 2.4 모니터를 옮겼는데 바로 써도 되나요?
작업용 프리뷰는 괜찮지만 최종 판정은 안 됩니다. 캘리브레이션 규정(V02)의 예외 상황을 확인하세요.

### 2.5 문서에 없는 걸 물어보면 어떻게 하나요?
추측해서 답하지 말고 컬러 수퍼바이저나 프로젝트 매니저에게 확인하세요. 특히 고객사 규격 수치는 반드시 원문으로 확인합니다.
