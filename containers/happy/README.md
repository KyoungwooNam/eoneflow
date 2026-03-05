# hap.py Containerfile

hap.py (Haplotype Comparison Tool) 이미지를 빌드하기 위한 Containerfile입니다.

## 사전 요구사항

- Podman이 설치되어 있어야 합니다.
- 빌드 시 인터넷 연결이 필요합니다 (GitHub에서 hap.py 소스 코드를 clone합니다).

## 빌드 방법

### 방법 1: build.sh 스크립트 사용 (권장)

가장 간단한 방법은 제공된 빌드 스크립트를 사용하는 것입니다:

```bash
# 기본 버전 (v0.3.15)으로 빌드하고 nkw0228에 push
./containers/happy/build.sh

# 특정 버전으로 빌드
./containers/happy/build.sh --version v0.3.15

# 특정 이미지 이름/태그로 빌드
./containers/happy/build.sh --version v0.3.15 --tag nkw0228/happy:v0.3.15

# 빌드만 하고 push는 하지 않음
./containers/happy/build.sh --version v0.3.15 --no-push
```

**옵션:**
- `--version <version>`: hap.py Git 태그 버전 지정 (기본값: v0.3.15)
- `--tag <tag>`: 이미지 태그 지정 (기본값: nkw0228/happy:<version>)
- `--no-push`: 빌드만 하고 push는 하지 않음

**기본 동작:**
- 기본 버전: `v0.3.15`
- 기본 이미지 이름: `nkw0228/happy`
- 빌드 후 자동으로 `nkw0228/happy:<version>`와 `nkw0228/happy:latest` 태그로 push

### 방법 2: Podman 직접 사용

프로젝트 루트 디렉토리에서 다음 명령어를 실행하세요:

```bash
# 기본 버전 (v0.3.15)으로 빌드
podman build \
    --build-arg HAPPY_VERSION=v0.3.15 \
    -f containers/happy/Containerfile \
    -t nkw0228/happy:v0.3.15 \
    .

# 빌드 후 push
podman push nkw0228/happy:v0.3.15
podman push nkw0228/happy:latest
```

## 사용 방법

빌드된 이미지를 사용하려면:

```bash
# nkw0228에서 pull하여 사용
podman pull nkw0228/happy:v0.3.15
podman run --rm nkw0228/happy:v0.3.15 /opt/hap.py/bin/hap.py --help

# 또는 최신 버전 사용
podman pull nkw0228/happy:latest
podman run --rm nkw0228/happy:latest /opt/hap.py/bin/hap.py --help
```

## 참고

- 이 Containerfile은 기존 `tmp/happy/hap.py/Dockerfile`을 기반으로 작성되었습니다.
- Ubuntu 18.04를 베이스 이미지로 사용합니다.
- hap.py 소스 코드는 GitHub에서 직접 clone합니다: `https://github.com/Illumina/hap.py.git`
- 기본적으로 `v0.3.15` 태그를 사용하여 빌드합니다.
- 빌드된 이미지는 자동으로 `nkw0228/happy`에 push됩니다.
- hap.py는 `/opt/hap.py`에 설치됩니다.
