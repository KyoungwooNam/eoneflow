# SpliceAI Containerfile

SpliceAI (Deep learning-based tool to identify splice variants) 이미지를 빌드하기 위한 Containerfile입니다.

## 사전 요구사항

- Podman이 설치되어 있어야 합니다.
- 빌드 시 인터넷 연결이 필요합니다 (GitHub에서 SpliceAI 소스 코드를 clone합니다).

## 빌드 방법

### 방법 1: build.sh 스크립트 사용 (권장)

가장 간단한 방법은 제공된 빌드 스크립트를 사용하는 것입니다:

```bash
# 태그 목록을 보여주고 선택받음
./containers/spliceai/build.sh

# 특정 버전으로 빌드
./containers/spliceai/build.sh --version v1.3.1

# 특정 이미지 이름/태그로 빌드
./containers/spliceai/build.sh --version v1.3.1 --tag nkw0228/spliceai:v1.3.1

# 빌드만 하고 push는 하지 않음
./containers/spliceai/build.sh --version v1.3.1 --no-push
```

**옵션:**
- `--version <version>`: SpliceAI Git 태그 버전 지정 (기본값: 태그 목록에서 선택)
- `--tag <tag>`: 이미지 태그 지정 (기본값: nkw0228/spliceai:<version>)
- `--no-push`: 빌드만 하고 push는 하지 않음

**기본 동작:**
- 버전 미지정 시: 태그 목록을 표시하고 사용자 선택을 받음
- 기본 이미지 이름: `nkw0228/spliceai`
- 빌드 후 자동으로 `nkw0228/spliceai:<version>` 태그로 push

### 방법 2: Podman 직접 사용

프로젝트 루트 디렉토리에서 다음 명령어를 실행하세요:

```bash
# 특정 버전으로 빌드
podman build \
    --build-arg SPLICEAI_VERSION=v1.3.1 \
    -f containers/spliceai/Containerfile \
    -t nkw0228/spliceai:v1.3.1 \
    .

# 빌드 후 push
podman push nkw0228/spliceai:v1.3.1
```

## 사용 방법

빌드된 이미지를 사용하려면:

```bash
# nkw0228에서 pull하여 사용
podman pull nkw0228/spliceai:v1.3.1
podman run --rm nkw0228/spliceai:v1.3.1 spliceai --help

# SpliceAI 실행 예시
podman run --rm \
  -v /path/to/data:/data \
  -v /path/to/reference:/reference \
  nkw0228/spliceai:v1.3.1 \
  spliceai \
  -I /data/input.vcf \
  -O /data/output.vcf \
  -R /reference/genome.fa \
  -A grch37
```

## 참고

- SpliceAI 소스 코드는 GitHub에서 직접 clone합니다: `https://github.com/Illumina/SpliceAI.git`
- SpliceAI는 Python 패키지이며 `setup.py`를 사용하여 설치합니다.
- SpliceAI는 TensorFlow 1.15.5를 사용합니다 (tensorflow>=1.2.0 요구사항 충족).
- 태그 형식은 v로 시작합니다 (예: v1.3.1, v1.3.0).
- SpliceAI는 유전자 변이의 스플라이싱에 미치는 영향을 예측하는 딥러닝 기반 도구입니다.
- GENCODE V24 canonical annotation 파일이 패키지에 포함되어 있습니다 (grch37 또는 grch38 사용 가능).
