# VerifyBamID Container

VerifyBamID는 DNA 샘플 오염도를 추정하는 도구입니다. 이 컨테이너는 VerifyBamID를 실행하기 위한 환경을 제공합니다.

## 개요

- **도구**: VerifyBamID
- **설명**: DNA 샘플 오염도 추정 도구
- **소스**: [GitHub - Griffan/VerifyBamID](https://github.com/Griffan/VerifyBamID)
- **빌드 시스템**: CMake
- **의존성**: htslib

## 빌드 방법

### build.sh 스크립트 사용 (권장)

```bash
# 태그 목록을 보여주고 선택받기
./containers/verifybamid/build.sh

# 특정 버전 지정
./containers/verifybamid/build.sh --version v2.0.1

# push 없이 빌드만
./containers/verifybamid/build.sh --version v2.0.1 --no-push
```

### Podman 직접 빌드

```bash
podman build \
    --build-arg VERIFYBAMID_VERSION=v2.0.1 \
    -f containers/verifybamid/Containerfile \
    -t nkw0228/verifybamid:v2.0.1 .
```

## 사용 방법

### 기본 실행

```bash
podman run --rm nkw0228/verifybamid:v2.0.1 VerifyBamID
```

### 실제 사용 예시

```bash
# BAM 파일의 오염도 추정
podman run --rm \
    -v /path/to/data:/data \
    nkw0228/verifybamid:v2.0.1 \
    VerifyBamID \
    --UDPath /data/resource/1000g.100k.b37.vcf.gz.dat.UD \
    --BedPath /data/resource/1000g.100k.b37.vcf.gz.dat.bed \
    --MeanPath /data/resource/1000g.100k.b37.vcf.gz.dat.mu \
    --Reference /data/reference/human_g1k_v37.fasta \
    --BamFile /data/sample.bam
```

## 주요 기능

- DNA 샘플 오염도 추정
- BAM/CRAM 파일 지원
- GRCh37 및 GRCh38 참조 게놈 지원

## 참고 자료

- [VerifyBamID GitHub 저장소](https://github.com/Griffan/VerifyBamID)
- [VerifyBamID 논문](https://doi.org/10.1101/gr.246934.118)

## 버전 정보

기본 버전: `v2.0.1`

사용 가능한 버전 목록은 `build.sh` 스크립트를 실행하면 확인할 수 있습니다.
