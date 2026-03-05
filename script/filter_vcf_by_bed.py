#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
BED 영역 안에 있는 SNP만 VCF에서 추려서 출력하는 스크립트.

- BED: 0-based half-open [start, end) 구간.
- VCF: 1-based position 기준으로 BED 구간에 포함되는지 판단.
- SNP만: REF/ALT가 단일 염기인 변이만 포함 (indel 제외).
- rs list: 해당 파일에 적힌 rs ID 변이도 BED와 무관하게 포함.
- AF 필터: rs list 변이는 조건 없이 통과, BED 영역 변이만 AF 0.3~0.7인 것만 출력 (기본 적용).

Usage:
  python3 filter_vcf_by_bed.py --bed regions.bed --vcf input.vcf.gz -o filtered.vcf.gz
  python3 filter_vcf_by_bed.py --bed regions.bed --vcf input.vcf --rs-list rs_ids.txt -o filtered.vcf
  python3 filter_vcf_by_bed.py --bed regions.bed --vcf input.vcf -o out.vcf --no-af-filter  # AF 필터 비활성화
"""

from __future__ import annotations

import argparse
import gzip
import logging
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def _norm_chrom(c: str) -> str:
    """BED/VCF chromosome 이름 정규화 (chr 제거)."""
    return str(c).replace("chr", "").replace("Chr", "").replace("CHR", "")


def load_bed_regions(bed_path: Path) -> List[Tuple[str, int, int]]:
    """
    BED 파일에서 (chrom, start, end) 리스트 로드.
    BED는 0-based half-open [start, end).

    Args:
        bed_path: BED 파일 경로.

    Returns:
        (chrom, start, end) 튜플 리스트. chrom은 'chr' 제거된 형태.
    """
    regions: List[Tuple[str, int, int]] = []
    with open(bed_path) as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            parts = line.strip().split("\t")
            if len(parts) < 3:
                continue
            chrom = _norm_chrom(parts[0])
            start = int(parts[1])
            end = int(parts[2])
            if start >= end:
                continue
            regions.append((chrom, start, end))
    return regions


def build_chrom_intervals(
    regions: List[Tuple[str, int, int]],
) -> Dict[str, List[Tuple[int, int]]]:
    """
    BED 구간을 염색체별로 묶어 (start, end) 리스트로 반환.
    각 (start, end)는 0-based half-open.

    Args:
        regions: load_bed_regions() 반환값.

    Returns:
        chrom -> [(start, end), ...] (정렬·병합 없음).
    """
    by_chrom: Dict[str, List[Tuple[int, int]]] = defaultdict(list)
    for chrom, start, end in regions:
        by_chrom[chrom].append((start, end))
    for chrom in by_chrom:
        by_chrom[chrom].sort(key=lambda x: (x[0], x[1]))
    return dict(by_chrom)


def pos_in_regions(
    chrom: str,
    pos_1based: int,
    intervals: Dict[str, List[Tuple[int, int]]],
) -> bool:
    """
    1-based position이 BED 구간 안에 있는지 확인.
    BED는 0-based [start, end) 이므로 1-based pos는 start < pos <= end 이면 포함.

    Args:
        chrom: 염색체 (chr 없이).
        pos_1based: VCF 기준 1-based position.
        intervals: build_chrom_intervals() 반환값.

    Returns:
        해당 위치가 어떤 BED 구간 안에 있으면 True.
    """
    chrom_norm = _norm_chrom(chrom)
    if chrom_norm not in intervals:
        return False
    for start, end in intervals[chrom_norm]:
        # 0-based [start, end) -> 1-based 포함 조건: start < pos <= end
        if start < pos_1based <= end:
            return True
        if pos_1based <= start:
            break
    return False


def is_snp(ref: str, alts: Tuple[str, ...]) -> bool:
    """
    단일 염기 치환(SNP) 여부.
    REF와 모든 ALT가 길이 1이어야 함.

    Args:
        ref: REF 문자열.
        alts: ALT 튜플 (없으면 ()).

    Returns:
        SNP이면 True.
    """
    if len(ref) != 1 or not alts:
        return False
    return all(len(alt) == 1 for alt in alts)


def load_rs_set(rs_list_path: Path) -> Set[str]:
    """
    rs ID 목록 파일에서 'rs'로 시작하는 ID만 수집.

    Args:
        rs_list_path: 한 줄에 하나 이상의 rs ID (쉼표/공백 구분 가능).

    Returns:
        rs ID 집합.
    """
    out: Set[str] = set()
    with open(rs_list_path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            for part in line.replace(",", " ").split():
                part = part.strip()
                if part.startswith("rs"):
                    out.add(part)
    return out


def variant_id_in_rs_set(vcf_id_field: str, rs_set: Set[str]) -> bool:
    """
    VCF ID 컬럼(세미콜론 구분 가능)에 rs_set에 있는 ID가 하나라도 있는지 확인.

    Args:
        vcf_id_field: VCF 3번째 컬럼 (ID).
        rs_set: load_rs_set() 반환값.

    Returns:
        rs_set과 겹치는 ID가 있으면 True.
    """
    if not vcf_id_field or not rs_set:
        return False
    for vid in vcf_id_field.replace(";", " ").split():
        vid = vid.strip()
        if vid in rs_set:
            return True
    return False


def get_af_from_vcf_line(parts: List[str]) -> Optional[float]:
    """
    VCF 한 줄(컬럼 리스트)에서 allele frequency 추출.
    INFO의 AF 사용, 없으면 FORMAT의 AD로 첫 번째 샘플에서 계산.

    Args:
        parts: VCF 행을 탭으로 split한 리스트 (#CHROM, POS, ID, REF, ALT, QUAL, FILTER, INFO, ...).

    Returns:
        첫 번째 ALT에 대한 AF (0.0~1.0), 계산 불가 시 None.
    """
    if len(parts) < 8:
        return None
    info = parts[7]
    # INFO에서 AF= 추출 (쉼표 구분 다중 ALT 시 첫 값 사용)
    for field in info.split(";"):
        field = field.strip()
        if field.startswith("AF="):
            raw = field[3:].strip()
            if not raw:
                return None
            first_af = raw.split(",")[0].strip()
            try:
                af = float(first_af)
                if 0 <= af <= 1:
                    return af
            except ValueError:
                pass
            return None
    # FORMAT/AD에서 첫 샘플로 계산 (AD=ref,alt 또는 ref,alt1,alt2,...)
    if len(parts) < 10:
        return None
    fmt = parts[8]
    sample_str = parts[9]
    fmt_fields = fmt.split(":")
    try:
        ad_idx = fmt_fields.index("AD")
    except ValueError:
        return None
    sample_fields = sample_str.split(":")
    if ad_idx >= len(sample_fields):
        return None
    ad_str = sample_fields[ad_idx]
    try:
        ad_vals = [int(x) for x in ad_str.split(",")]
    except ValueError:
        return None
    if len(ad_vals) < 2:
        return None
    ref_count = ad_vals[0]
    alt_count = ad_vals[1]
    depth = ref_count + alt_count
    if depth <= 0:
        return None
    return alt_count / depth


def run_filter(
    bed_path: Path,
    vcf_path: Path,
    out_path: Path | None,
    snp_only: bool = True,
    rs_list_path: Optional[Path] = None,
    af_min: Optional[float] = 0.3,
    af_max: Optional[float] = 0.7,
) -> None:
    """
    BED 영역 안의 변이 + (선택) rs list에 있는 변이를 추려서 VCF로 출력.
    rs list 변이는 AF 무관 통과, BED만 켜져 있으면 0.3 <= AF <= 0.7인 것만 출력.

    Args:
        bed_path: BED 파일 경로.
        vcf_path: 입력 VCF (.vcf 또는 .vcf.gz).
        out_path: 출력 VCF 경로. None이면 stdout.
        snp_only: True면 SNP만, False면 BED 안의 모든 변이.
        rs_list_path: 있으면 이 파일에 적힌 rs ID 변이도 포함.
        af_min: AF 하한 (None이면 AF 필터 비활성화).
        af_max: AF 상한 (None이면 AF 필터 비활성화).
    """
    regions = load_bed_regions(bed_path)
    if not regions:
        logger.warning("BED에 유효한 구간이 없습니다: %s", bed_path)
    intervals = build_chrom_intervals(regions)
    logger.info("BED 구간 %d개 로드 (염색체 %d개)", len(regions), len(intervals))

    rs_set: Set[str] = set()
    if rs_list_path is not None:
        rs_set = load_rs_set(rs_list_path)
        logger.info("rs list %d개 로드: %s", len(rs_set), rs_list_path)

    is_gz = str(vcf_path).endswith(".gz")
    open_fn = gzip.open if is_gz else open
    mode = "rt" if is_gz else "r"

    out_is_stdout = out_path is None
    out_file = sys.stdout if out_is_stdout else (gzip.open(out_path, "wt") if str(out_path).endswith(".gz") else open(out_path, "w"))

    try:
        with open_fn(vcf_path, mode) as f:
            written = 0
            for line in f:
                line = line.rstrip("\n")
                if line.startswith("#"):
                    print(line, file=out_file)
                    continue
                parts = line.split("\t")
                if len(parts) < 5:
                    continue
                chrom = parts[0]
                try:
                    pos = int(parts[1])
                except ValueError:
                    continue
                vcf_id = parts[2] if len(parts) > 2 else ""
                ref = parts[3]
                alts = tuple(alt.strip() for alt in parts[4].split(",") if alt.strip())
                if snp_only and not is_snp(ref, alts):
                    continue
                in_bed = pos_in_regions(chrom, pos, intervals)
                in_rs_list = variant_id_in_rs_set(vcf_id, rs_set)
                if not in_bed and not in_rs_list:
                    continue
                # AF 필터: rs list는 조건 없이 통과, BED 영역만 0.3 <= AF <= 0.7 적용
                if in_bed and not in_rs_list and af_min is not None and af_max is not None:
                    af = get_af_from_vcf_line(parts)
                    if af is None or not (af_min <= af <= af_max):
                        continue
                print(line, file=out_file)
                written += 1
        if af_min is not None and af_max is not None:
            logger.info("출력 변이 %d개 (BED는 AF %.2f~%.2f, rs list는 조건 없음)", written, af_min, af_max)
        else:
            logger.info("출력 변이 %d개 (BED + rs list)", written)
    finally:
        if not out_is_stdout and out_file is not sys.stdout:
            out_file.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="BED 영역 안에 있는 SNP만 VCF에서 추려서 출력합니다.",
    )
    parser.add_argument(
        "--bed",
        type=Path,
        required=True,
        help="BED 파일 경로 (최소 3컬럼: chrom, start, end).",
    )
    parser.add_argument(
        "--vcf",
        type=Path,
        required=True,
        help="입력 VCF 경로 (.vcf 또는 .vcf.gz).",
    )
    parser.add_argument(
        "-o", "--output",
        type=Path,
        default=None,
        help="출력 VCF 경로. 생략 시 stdout.",
    )
    parser.add_argument(
        "--rs-list",
        type=Path,
        default=None,
        help="rs ID 목록 파일. 이 파일에 있는 ID 변이도 BED와 무관하게 VCF에 포함.",
    )
    parser.add_argument(
        "--all-variants",
        action="store_true",
        help="SNP만이 아니라 BED 안의 모든 변이 출력 (indel 포함).",
    )
    parser.add_argument(
        "--no-af-filter",
        action="store_true",
        help="AF 필터 비활성화 (0.3~0.7 기본 필터를 쓰지 않음).",
    )
    parser.add_argument(
        "--af-min",
        type=float,
        default=0.3,
        metavar="FLOAT",
        help="AF 하한 (기본: 0.3). --no-af-filter 시 무시.",
    )
    parser.add_argument(
        "--af-max",
        type=float,
        default=0.7,
        metavar="FLOAT",
        help="AF 상한 (기본: 0.7). --no-af-filter 시 무시.",
    )
    parser.add_argument(
        "-q", "--quiet",
        action="store_true",
        help="로그 최소화.",
    )
    args = parser.parse_args()

    if args.quiet:
        logging.getLogger(__name__).setLevel(logging.WARNING)

    if not args.bed.exists():
        logger.error("BED 파일이 없습니다: %s", args.bed)
        sys.exit(1)
    if not args.vcf.exists():
        logger.error("VCF 파일이 없습니다: %s", args.vcf)
        sys.exit(1)
    if args.rs_list is not None and not args.rs_list.exists():
        logger.error("rs list 파일이 없습니다: %s", args.rs_list)
        sys.exit(1)

    run_filter(
        bed_path=args.bed,
        vcf_path=args.vcf,
        out_path=args.output,
        snp_only=not args.all_variants,
        rs_list_path=args.rs_list,
        af_min=None if args.no_af_filter else args.af_min,
        af_max=None if args.no_af_filter else args.af_max,
    )


if __name__ == "__main__":
    main()
