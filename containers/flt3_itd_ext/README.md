# FLT3_ITD_ext Containerfile

FLT3_ITD_ext (FLT3-ITD detection tool) 이미지를 빌드하기 위한 Containerfile입니다.

## 사전 요구사항

- Podman이 설치되어 있어야 합니다.
- 빌드 시 인터넷 연결이 필요합니다 (GitHub에서 FLT3_ITD_ext 및 여러 의존성 도구 소스 코드를 clone합니다).

## 빌드 방법

### 방법 1: build.sh 스크립트 사용 (권장)

가장 간단한 방법은 제공된 빌드 스크립트를 사용하는 것입니다:

```bash
# 기본 버전(master)으로 빌드
./containers/flt3_itd_ext/build.sh

# 특정 버전으로 빌드
./containers/flt3_itd_ext/build.sh --version master

# 특정 이미지 이름/태그로 빌드
./containers/flt3_itd_ext/build.sh --version master --tag nkw0228/flt3_itd_ext:master

# 빌드만 하고 push는 하지 않음
./containers/flt3_itd_ext/build.sh --version master --no-push
```

**옵션:**
- `--version <version>`: FLT3_ITD_ext Git 브랜치/태그 버전 지정 (기본값: master)
- `--tag <tag>`: 이미지 태그 지정 (기본값: nkw0228/flt3_itd_ext:<version>)
- `--no-push`: 빌드만 하고 push는 하지 않음

**기본 동작:**
- 기본 버전: `master` 브랜치
- 기본 이미지 이름: `nkw0228/flt3_itd_ext`
- 빌드 후 자동으로 `nkw0228/flt3_itd_ext:<version>` 태그로 push

### 방법 2: Podman 직접 사용

프로젝트 루트 디렉토리에서 다음 명령어를 실행하세요:

```bash
# 특정 버전으로 빌드
podman build \
    --build-arg FLT3_ITD_EXT_VERSION=master \
    -f containers/flt3_itd_ext/Containerfile \
    -t nkw0228/flt3_itd_ext:master \
    .

# 빌드 후 push
podman push nkw0228/flt3_itd_ext:master
```

## 사용 방법

빌드된 이미지를 사용하려면:

```bash
# nkw0228에서 pull하여 사용
podman pull nkw0228/flt3_itd_ext:master
podman run --rm nkw0228/flt3_itd_ext:master perl /opt/flt3_itd_ext/bin/FLT3_ITD_ext.pl

# FLT3_ITD_ext 실행 예시
podman run --rm -v /path/to/data:/data nkw0228/flt3_itd_ext:master \
  perl /opt/flt3_itd_ext/bin/FLT3_ITD_ext.pl \
  -b /data/sample.bam \
  -o /data/output
```

## 참고

- FLT3_ITD_ext 소스 코드는 GitHub에서 직접 clone합니다: `https://github.com/ht50/FLT3_ITD_ext.git`
- FLT3_ITD_ext는 Perl 스크립트이며 별도의 빌드 과정이 필요 없습니다.
- FLT3_ITD_ext는 `/opt/flt3_itd_ext/bin/`에 설치됩니다.
- 기본 버전은 `master` 브랜치입니다 (태그가 없음).
- FLT3_ITD_ext는 다음 도구들에 의존합니다:
  - **bwa**: 서열 정렬 (v0.7.19)
  - **samtools**: BAM 파일 처리 (1.23)
  - **bedtools**: BAM/FASTQ 변환
  - **bbduk**: Adapter trimming (BBTools 39.01)
  - **sumaclust**: 클러스터링 도구
  - **fgbio**: UMI 처리 (2.0.2)
  - **Java**: fgbio 실행용 (OpenJDK 8)
- FLT3 reference 인덱스는 `/opt/flt3_itd_ext/data/`에 포함되어 있습니다.
