# bedtools Container

bedtools는 게놈 산술 연산을 위한 도구 모음입니다. 이 컨테이너는 bedtools를 실행하기 위한 환경을 제공합니다.

## 개요

- **도구**: bedtools
- **설명**: 게놈 산술 연산을 위한 스위스 아미 나이프 도구
- **소스**: [GitHub - arq5x/bedtools2](https://github.com/arq5x/bedtools2)
- **빌드 시스템**: Makefile
- **의존성**: zlib

## 빌드 방법

### build.sh 스크립트 사용 (권장)

```bash
# 태그 목록을 보여주고 선택받기
./containers/bedtools/build.sh

# 특정 버전 지정
./containers/bedtools/build.sh --version v2.31.1

# push 없이 빌드만
./containers/bedtools/build.sh --version v2.31.1 --no-push
```

### Podman 직접 빌드

```bash
podman build \
    --build-arg BEDTOOLS_VERSION=v2.31.1 \
    -f containers/bedtools/Containerfile \
    -t nkw0228/bedtools:v2.31.1 .
```

## 사용 방법

### 기본 실행

```bash
podman run --rm nkw0228/bedtools:v2.31.1 bedtools --version
```

### 실제 사용 예시

```bash
# BED 파일 교집합
podman run --rm \
    -v /path/to/data:/data \
    nkw0228/bedtools:v2.31.1 \
    bedtools intersect \
    -a /data/file1.bed \
    -b /data/file2.bed

# BAM 파일에서 coverage 계산
podman run --rm \
    -v /path/to/data:/data \
    nkw0228/bedtools:v2.31.1 \
    bedtools genomecov \
    -ibam /data/sample.bam \
    -g /data/genome.fa.fai
```

## 주요 기능

- **intersect**: 두 interval 파일의 교집합
- **merge**: interval 파일 병합
- **coverage**: coverage 계산
- **complement**: interval 보완
- **shuffle**: interval 셔플
- **getfasta**: FASTA 추출
- 기타 다양한 게놈 산술 연산 도구

## 참고 자료

- [bedtools GitHub 저장소](https://github.com/arq5x/bedtools2)
- [bedtools 문서](http://bedtools.readthedocs.org)
- [bedtools 논문](https://doi.org/10.1093/bioinformatics/btq033)

## 버전 정보

기본 버전: `v2.31.1`

사용 가능한 버전 목록은 `build.sh` 스크립트를 실행하면 확인할 수 있습니다.
