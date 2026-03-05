#!/bin/bash
#
# ART-DeCo Container Build Script
# 
# ART-DeCo 컨테이너 이미지를 빌드하고 nkw0228에 push하는 스크립트
# 
# 사용 방법:
#   ./containers/artdeco/build.sh [--tag <tag_name>] [--no-push]
# 
# 예시:
#   ./containers/artdeco/build.sh  # 기본 태그로 빌드 및 push
#   ./containers/artdeco/build.sh --tag nkw0228/artdeco:custom
#   ./containers/artdeco/build.sh --no-push  # push 없이 빌드만
# 
# @author Bioinformatics Team
# @date 2026-01-25

set -e

# 색상 정의
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# 스크립트 위치에서 프로젝트 루트 디렉토리 계산
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONTAINERS_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECT_ROOT="$(cd "$CONTAINERS_DIR/.." && pwd)"
ARTDECO_DIR="${CONTAINERS_DIR}/artdeco"
CONTAINERFILE="${ARTDECO_DIR}/Containerfile"

# 기본값 설정
IMAGE_NAME="nkw0228/artdeco"
IMAGE_TAG=""  # 빈 값이면 버전 자동 감지
PUSH_IMAGE=true

# Containerfile 확인
if [ ! -f "$CONTAINERFILE" ]; then
    echo -e "${RED}ERROR: Containerfile을 찾을 수 없습니다: ${CONTAINERFILE}${NC}"
    exit 1
fi

# 파라미터 처리
while [[ $# -gt 0 ]]; do
    case $1 in
        --tag)
            FULL_TAG="$2"
            # 태그에서 이미지 이름과 태그 분리
            if [[ "$FULL_TAG" == *":"* ]]; then
                IMAGE_NAME="${FULL_TAG%%:*}"
                IMAGE_TAG="${FULL_TAG##*:}"
            else
                IMAGE_NAME="$FULL_TAG"
                IMAGE_TAG="latest"
            fi
            shift 2
            ;;
        --no-push)
            PUSH_IMAGE=false
            shift
            ;;
        *)
            echo -e "${RED}알 수 없는 옵션: $1${NC}"
            echo "사용 방법: $0 [--tag <tag_name>] [--no-push]"
            exit 1
            ;;
    esac
done

# 버전이 지정되지 않았으면 임시로 다운로드하여 버전 확인
if [ -z "$IMAGE_TAG" ]; then
    echo -e "${YELLOW}버전 정보를 확인하는 중...${NC}"
    TEMP_DIR=$(mktemp -d)
    cd "$TEMP_DIR"
    wget -q -O ART-DeCo.tar.gz "https://sourceforge.net/projects/ngs-art-deco/files/ART-DeCo.tar.gz/download" 2>/dev/null
    if [ -f ART-DeCo.tar.gz ]; then
        tar -xzf ART-DeCo.tar.gz 2>/dev/null
        DETECTED_VERSION=$(grep -i "version:" ART-DeCo/scripts/ART-DeCo.pl 2>/dev/null | head -1 | sed -n 's/.*version:\s*\([0-9.]*\).*/\1/p' || echo "latest")
        rm -rf "$TEMP_DIR"
        if [ "$DETECTED_VERSION" != "latest" ] && [ -n "$DETECTED_VERSION" ]; then
            IMAGE_TAG="v${DETECTED_VERSION}"
            echo -e "${GREEN}감지된 버전: ${DETECTED_VERSION} -> 태그: ${IMAGE_TAG}${NC}"
        else
            IMAGE_TAG="latest"
            echo -e "${YELLOW}버전을 감지할 수 없어 'latest' 태그를 사용합니다.${NC}"
        fi
    else
        IMAGE_TAG="latest"
        echo -e "${YELLOW}다운로드 실패. 'latest' 태그를 사용합니다.${NC}"
        rm -rf "$TEMP_DIR"
    fi
    echo ""
fi

# 이미지 태그 생성
TAG="${IMAGE_NAME}:${IMAGE_TAG}"

# 빌드 시작
echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}ART-DeCo 컨테이너 이미지 빌드${NC}"
echo -e "${BLUE}========================================${NC}"
echo -e "${YELLOW}프로젝트 루트: ${PROJECT_ROOT}${NC}"
echo -e "${YELLOW}Containerfile: ${CONTAINERFILE}${NC}"
echo -e "${YELLOW}ART-DeCo 소스: SourceForge에서 다운로드${NC}"
echo -e "${YELLOW}이미지 태그: ${TAG}${NC}"
if [ "$PUSH_IMAGE" = true ]; then
    echo -e "${YELLOW}Push 대상: ${IMAGE_NAME}${NC}"
fi
echo ""

# Podman 빌드 실행
echo -e "${YELLOW}빌드 시작...${NC}"
cd "$PROJECT_ROOT"

if podman build \
    -f "$CONTAINERFILE" \
    -t "$TAG" \
    .; then
    echo ""
    echo -e "${GREEN}========================================${NC}"
    echo -e "${GREEN}빌드 완료!${NC}"
    echo -e "${GREEN}========================================${NC}"
    echo -e "${GREEN}이미지 태그: ${TAG}${NC}"
    echo ""
    
    # 이미지 push
    if [ "$PUSH_IMAGE" = true ]; then
        echo -e "${YELLOW}이미지 push 시작...${NC}"
        if podman push "$TAG"; then
            echo -e "${GREEN}이미지 push 완료: ${TAG}${NC}"
        else
            echo -e "${RED}이미지 push 실패: ${TAG}${NC}"
            exit 1
        fi
        
        echo ""
        echo -e "${GREEN}========================================${NC}"
        echo -e "${GREEN}모든 작업 완료!${NC}"
        echo -e "${GREEN}========================================${NC}"
    else
        echo -e "${YELLOW}Push는 건너뜁니다 (--no-push 옵션)${NC}"
    fi
    
    echo ""
    echo -e "${BLUE}사용 예시:${NC}"
    echo -e "  podman run --rm ${TAG} perl /opt/artdeco/bin/ART-DeCo.pl -h"
    exit 0
else
    echo ""
    echo -e "${RED}========================================${NC}"
    echo -e "${RED}빌드 실패!${NC}"
    echo -e "${RED}========================================${NC}"
    exit 1
fi
