# fgbio Containerfile

fgbio (Fulcrum Genomics bioinformatics tools) 이미지를 빌드하기 위한 Containerfile입니다.

## 사전 요구사항

- Podman이 설치되어 있어야 합니다.
- 빌드 시 인터넷 연결이 필요합니다 (GitHub에서 fgbio 소스 코드를 clone합니다).

## 빌드 방법

### 방법 1: build.sh 스크립트 사용 (권장)

가장 간단한 방법은 제공된 빌드 스크립트를 사용하는 것입니다:

```bash
# 최신 버전 자동 감지 및 빌드하고 nkw0228에 push
./containers/fgbio/build.sh

# 특정 버전으로 빌드
./containers/fgbio/build.sh --version 2.0.2

# 특정 이미지 이름/태그로 빌드
./containers/fgbio/build.sh --version 2.0.2 --tag nkw0228/fgbio:2.0.2

# 빌드만 하고 push는 하지 않음
./containers/fgbio/build.sh --version 2.0.2 --no-push
```

**옵션:**
- `--version <version>`: fgbio Git 태그 버전 지정 (기본값: 최신 버전 자동 감지)
- `--tag <tag>`: 이미지 태그 지정 (기본값: nkw0228/fgbio:<version>)
- `--no-push`: 빌드만 하고 push는 하지 않음

**기본 동작:**
- 버전 미지정 시: 최신 태그 자동 감지
- 기본 이미지 이름: `nkw0228/fgbio`
- 빌드 후 자동으로 `nkw0228/fgbio:<version>`와 `nkw0228/fgbio:latest` 태그로 push

### 방법 2: Podman 직접 사용

프로젝트 루트 디렉토리에서 다음 명령어를 실행하세요:

```bash
# 특정 버전으로 빌드
podman build \
    --build-arg FGBIO_VERSION=2.0.2 \
    -f containers/fgbio/Containerfile \
    -t nkw0228/fgbio:2.0.2 \
    .

# 빌드 후 push
podman push nkw0228/fgbio:2.0.2
podman push nkw0228/fgbio:latest
```

## 사용 방법

빌드된 이미지를 사용하려면:

```bash
# nkw0228에서 pull하여 사용
podman pull nkw0228/fgbio:2.0.2
podman run --rm nkw0228/fgbio:2.0.2 fgbio --help

# 또는 최신 버전 사용
podman pull nkw0228/fgbio:latest
podman run --rm nkw0228/fgbio:latest fgbio --help

# fgbio 실행 예시
podman run --rm -v /path/to/data:/data nkw0228/fgbio:2.0.2 \
  fgbio ExtractUmisFromBam -i /data/input.bam -o /data/output.bam
```

## 참고

- fgbio 소스 코드는 GitHub에서 직접 clone합니다: `https://github.com/fulcrumgenomics/fgbio.git`
- fgbio는 Scala 프로젝트이며 sbt로 빌드합니다.
- Git LFS를 사용하므로 git-lfs가 필요합니다.
- fgbio는 `/opt/fgbio/bin/fgbio`에 설치됩니다.
- 태그 형식은 v 없이 숫자만 사용합니다 (예: 1.0.0, 2.0.2, 3.1.1).
