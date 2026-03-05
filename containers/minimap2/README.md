# Minimap2 Containerfile

Minimap2 (pairwise aligner for genomic and spliced nucleotide sequences) 이미지를 빌드하기 위한 Containerfile입니다.

- 소스: [lh3/minimap2](https://github.com/lh3/minimap2)
- 용도: long/short read 매핑, splice-aware 정렬, read overlap 등

## 사전 요구사항

- Podman이 설치되어 있어야 합니다.
- 빌드 시 인터넷 연결이 필요합니다 (GitHub에서 Minimap2 소스 코드를 clone합니다).

## 빌드 방법

### 방법 1: build.sh 스크립트 사용 (권장)

```bash
# 태그 목록을 보여주고 버전 선택 후 빌드 및 push
./containers/minimap2/build.sh

# 특정 버전으로 빌드
./containers/minimap2/build.sh --version v2.30

# 특정 이미지 이름/태그로 빌드
./containers/minimap2/build.sh --version v2.30 --tag nkw0228/minimap2:v2.30

# 빌드만 하고 push는 하지 않음
./containers/minimap2/build.sh --version v2.30 --no-push
```

**옵션:**
- `--version <version>`: Minimap2 Git 태그 버전 지정 (예: v2.30)
- `--tag <tag>`: 이미지 태그 지정 (기본값: nkw0228/minimap2:<version>)
- `--no-push`: 빌드만 하고 push는 하지 않음

### 방법 2: Podman 직접 사용

프로젝트 루트 디렉토리에서:

```bash
podman build \
    --build-arg MINIMAP2_VERSION=v2.30 \
    -f containers/minimap2/Containerfile \
    -t nkw0228/minimap2:v2.30 \
    .

podman push nkw0228/minimap2:v2.30
```

## 사용 방법

```bash
# 도움말
podman run --rm nkw0228/minimap2:v2.30 minimap2 --help

# Long read 매핑 예시 (ONT)
podman run --rm -v /path/to/data:/data nkw0228/minimap2:v2.30 \
  minimap2 -ax map-ont /data/ref.fa /data/ont.fq.gz > /data/aln.sam

# Short read 매핑 예시
podman run --rm -v /path/to/data:/data nkw0228/minimap2:v2.30 \
  minimap2 -ax sr /data/ref.fa /data/r1.fq /data/r2.fq > /data/aln.sam
```

## 참고

- Minimap2 소스: `https://github.com/lh3/minimap2.git`
- 태그 형식: v2.30, v2.29 등 (v{major}.{minor})
- 설치 경로: `/opt/minimap2/bin/minimap2`
- 빌드 요구사항: C 컴파일러, make, zlib (Containerfile에서 자동 설치)
