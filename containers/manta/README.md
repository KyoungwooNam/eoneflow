# Manta Containerfile

Manta (Structural variant and indel caller) 이미지를 빌드하기 위한 Containerfile입니다.

## 사전 요구사항

- Podman이 설치되어 있어야 합니다.
- 빌드 시 인터넷 연결이 필요합니다 (GitHub에서 Manta 소스 코드를 clone합니다).

## 빌드 방법

### 방법 1: build.sh 스크립트 사용 (권장)

가장 간단한 방법은 제공된 빌드 스크립트를 사용하는 것입니다:

```bash
# 태그 목록을 보여주고 선택받음
./containers/manta/build.sh

# 특정 버전으로 빌드
./containers/manta/build.sh --version v1.6.0

# 특정 이미지 이름/태그로 빌드
./containers/manta/build.sh --version v1.6.0 --tag nkw0228/manta:v1.6.0

# 빌드만 하고 push는 하지 않음
./containers/manta/build.sh --version v1.6.0 --no-push
```

**옵션:**
- `--version <version>`: Manta Git 태그 버전 지정 (기본값: 태그 목록에서 선택)
- `--tag <tag>`: 이미지 태그 지정 (기본값: nkw0228/manta:<version>)
- `--no-push`: 빌드만 하고 push는 하지 않음

**기본 동작:**
- 버전 미지정 시: 태그 목록을 표시하고 사용자 선택을 받음
- 기본 이미지 이름: `nkw0228/manta`
- 빌드 후 자동으로 `nkw0228/manta:<version>` 태그로 push

### 방법 2: Podman 직접 사용

프로젝트 루트 디렉토리에서 다음 명령어를 실행하세요:

```bash
# 특정 버전으로 빌드
podman build \
    --build-arg MANTA_VERSION=v1.6.0 \
    -f containers/manta/Containerfile \
    -t nkw0228/manta:v1.6.0 \
    .

# 빌드 후 push
podman push nkw0228/manta:v1.6.0
```

## 사용 방법

빌드된 이미지를 사용하려면:

```bash
# nkw0228에서 pull하여 사용
podman pull nkw0228/manta:v1.6.0
podman run --rm nkw0228/manta:v1.6.0 configManta.py --version

# Manta 실행 예시
podman run --rm -v /path/to/data:/data nkw0228/manta:v1.6.0 \
  configManta.py --bam /data/tumor.bam --referenceFasta /data/reference.fa
```

## 참고

- Manta 소스 코드는 GitHub에서 직접 clone합니다: `https://github.com/Illumina/manta.git`
- Manta는 C++ 프로젝트이며 CMake를 사용하여 빌드합니다.
- Manta는 `/opt/manta/bin/`에 설치됩니다.
- 태그 형식은 v로 시작합니다 (예: v1.6.0, v1.5.1, v1.4.0).
