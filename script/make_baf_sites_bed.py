#!/usr/bin/env python3
"""
BED 영역(또는 특정 유전자 구간) 안의 gnomAD 변이 전부 + rs 리스트 변이 전부 → VCF 출력. (AF 조건 없음)

Usage:
  python3 make_baf_sites_bed.py --bed reference/refseq/target_genes_mane_expanded.bed --gene TP53 --rs-list reference/templates/rs_ids.txt -o baf_sites.vcf
  python3 make_baf_sites_bed.py --bed my_regions.bed --rs-list reference/templates/rs_ids.txt
"""

import argparse
import gzip
import logging
import subprocess
import tempfile
import yaml
from pathlib import Path
from typing import List, Optional, Set, Tuple

import pysam

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def _norm_chrom(c: str) -> str:
    return str(c).replace("chr", "").replace("Chr", "").replace("CHR", "")


def resolve_project_root(config_path: Path) -> Path:
    if config_path.is_absolute():
        if config_path.parent.name == "src":
            return config_path.parent.parent.resolve()
        return config_path.parent.resolve()
    resolved = Path.cwd() / config_path
    if resolved.parent.name == "src":
        return resolved.parent.parent.resolve()
    return Path.cwd()


def load_rs_set(rs_list_path: Path) -> Set[str]:
    out = set()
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


def load_bed_regions(
    bed_path: Path,
    gene_name: Optional[str] = None,
) -> List[Tuple[str, int, int]]:
    """
    BED에서 (chrom, start, end) 리스트. 최소 3컬럼.
    gene_name 이 주어지고 7컬럼 이상이면 7번째 컬럼(1-based)이 gene_name 인 행만.
    """
    regions = []
    with open(bed_path) as f:
        for line in f:
            if line.startswith("#"):
                continue
            parts = line.strip().split("\t")
            if len(parts) < 3:
                continue
            if gene_name is not None and len(parts) >= 7 and parts[6].strip() != gene_name:
                continue
            chrom = _norm_chrom(parts[0])
            start = int(parts[1])
            end = int(parts[2])
            regions.append((chrom, start, end))
    return sorted(regions)


def _vcf_contig(vcf: pysam.VariantFile, chrom: str) -> str:
    try:
        vcf.fetch(chrom, 0, 1)
        return chrom
    except (ValueError, KeyError):
        pass
    return f"chr{chrom}" if not chrom.startswith("chr") else chrom[3:]


def _vcf_line_key(line: str) -> Tuple[str, int]:
    parts = line.split("\t", 2)
    if len(parts) < 2:
        return ("", 0)
    return (_norm_chrom(parts[0]), int(parts[1]))


def get_vcf_header(vcf_gz: Path) -> str:
    try:
        vcf = pysam.VariantFile(str(vcf_gz))
        buf = []
        for h in vcf.header.records:
            buf.append(str(h))
        buf.append(str(vcf.header))
        vcf.close()
        return "\n".join(buf) if buf else ""
    except Exception:
        pass
    r = subprocess.run(
        ["bcftools", "view", "-h", str(vcf_gz)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return r.stdout if r.returncode == 0 else ""


def get_region_variants_bcftools(vcf_gz: Path, region_bed: Path) -> List[str]:
    """BED 영역 변이 전부: bcftools view -R (AF 조건 없음)."""
    cmd = ["bcftools", "view", "-R", str(region_bed), str(vcf_gz)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(f"bcftools view 실패: {r.stderr}")
    return [ln for ln in r.stdout.splitlines() if ln and not ln.startswith("#")]


def get_region_variants_pysam(
    vcf_gz: Path,
    regions: List[Tuple[str, int, int]],
) -> List[str]:
    """pysam으로 구간 fetch 후 변이 전부 수집 (AF 조건 없음)."""
    vcf_in = pysam.VariantFile(str(vcf_gz))
    with tempfile.NamedTemporaryFile(mode="w", suffix=".vcf", delete=False) as tmp:
        tmp_path = tmp.name
    try:
        vcf_out = pysam.VariantFile(tmp_path, "w", header=vcf_in.header)
        seen = set()
        for (chrom, start, end) in regions:
            contig = _vcf_contig(vcf_in, chrom)
            for rec in vcf_in.fetch(contig, start, end):
                key = (_norm_chrom(rec.chrom), rec.pos)
                if key in seen:
                    continue
                seen.add(key)
                vcf_out.write(rec)
        vcf_out.close()
        vcf_in.close()
        out_lines = []
        with open(tmp_path) as f:
            for ln in f:
                if ln.startswith("#"):
                    continue
                out_lines.append(ln.rstrip("\n"))
        return out_lines
    finally:
        Path(tmp_path).unlink(missing_ok=True)


def get_rs_variant_lines_bcftools(vcf_gz: Path, rs_list_path: Path) -> Optional[List[str]]:
    """rs 변이만 (AF 무관). bcftools view -i 'ID=@file'."""
    cmd = ["bcftools", "view", "-i", f"ID=@{rs_list_path}", str(vcf_gz)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        return None
    return [ln for ln in r.stdout.splitlines() if ln and not ln.startswith("#")]


def get_rs_variant_lines_stream(vcf_gz: Path, rs_set: Set[str]) -> List[str]:
    """rs 변이만 (AF 무관). VCF 스트리밍."""
    lines = []
    open_fn = gzip.open if str(vcf_gz).endswith(".gz") else open
    mode = "rt" if str(vcf_gz).endswith(".gz") else "r"
    with open_fn(vcf_gz, mode) as f:
        for line in f:
            if line.startswith("#"):
                continue
            parts = line.strip().split("\t")
            if len(parts) < 3:
                continue
            if (parts[2] or "").strip() not in rs_set:
                continue
            lines.append(line.rstrip("\n"))
    return lines


def merge_variant_lines(
    lines_region: List[str],
    lines_rs: List[str],
) -> List[str]:
    """(chrom, pos) 기준 중복 제거 후 정렬."""
    by_key = {}
    for ln in lines_region:
        k = _vcf_line_key(ln)
        if k not in by_key:
            by_key[k] = ln
    for ln in lines_rs:
        k = _vcf_line_key(ln)
        if k not in by_key:
            by_key[k] = ln
    return [by_key[k] for k in sorted(by_key.keys(), key=lambda x: (x[0], x[1]))]


def write_vcf(out_path: Path, header: str, variant_lines: List[str]) -> None:
    with open(out_path, "w") as f:
        if header and not header.endswith("\n"):
            header = header + "\n"
        f.write(header)
        for ln in variant_lines:
            f.write(ln + "\n")
    logger.info(f"VCF 저장: {out_path} (변이 {len(variant_lines)}개)")


def main():
    parser = argparse.ArgumentParser(
        description="BED 영역 내 gnomAD 변이 전부 + rs 변이 전부 → VCF (AF 조건 없음)"
    )
    parser.add_argument("--config", type=str, default="config.yaml", help="config.yaml 경로")
    parser.add_argument("--bed", type=str, required=True, help="영역 BED 파일 (최소 chrom,start,end; 7컬럼 이상이면 --gene 과 조합)")
    parser.add_argument("--gene", type=str, default=None, help="유전자명 지정 시 BED 7번째 컬럼이 해당 유전자인 행만 사용")
    parser.add_argument("--rs-list", type=str, required=True, help="rs ID 목록 파일")
    parser.add_argument("-o", "--output", type=str, default="baf_sites.vcf", help="출력 VCF 파일 경로 (기본: baf_sites.vcf)")
    args = parser.parse_args()

    config_path = Path(args.config)
    if not config_path.is_absolute() and not config_path.exists():
        config_path = Path(__file__).resolve().parent / "config.yaml"
    if not config_path.exists():
        raise FileNotFoundError(f"Config 없음: {config_path}")

    with open(config_path) as f:
        config = yaml.safe_load(f)

    root = resolve_project_root(config_path)
    ref_dir = root / config["reference"]["base_dir"]
    gnomad_gz = ref_dir / config["reference"]["gnomad_vcf_gz_file"]

    bed_path = Path(args.bed).resolve()
    if not bed_path.exists():
        raise FileNotFoundError(f"BED 없음: {bed_path}")
    if not gnomad_gz.exists():
        raise FileNotFoundError(f"gnomAD VCF 없음: {gnomad_gz}")

    rs_path = Path(args.rs_list).resolve()
    if not rs_path.exists():
        raise FileNotFoundError(f"rs 리스트 없음: {rs_path}")

    rs_set = load_rs_set(rs_path)
    logger.info(f"rs 리스트: {len(rs_set)}개")

    regions = load_bed_regions(bed_path, gene_name=args.gene)
    logger.info(f"BED 영역: {len(regions)}개" + (f" (유전자 {args.gene})" if args.gene else ""))

    if not regions:
        raise ValueError("BED에서 추출한 영역이 없습니다. --gene 이나 BED 내용을 확인하세요.")

    # 영역 내 변이 전부 (AF 조건 없음)
    lines_region: List[str] = []
    with tempfile.NamedTemporaryFile(mode="w", suffix=".bed", delete=False) as tmp:
        for (c, s, e) in regions:
            tmp.write(f"{c}\t{s}\t{e}\n")
    tmp_bed = Path(tmp.name)
    try:
        try:
            lines_region = get_region_variants_bcftools(gnomad_gz, tmp_bed)
            logger.info(f"영역 내 변이: {len(lines_region)}개 (bcftools)")
        except (RuntimeError, FileNotFoundError) as e:
            logger.warning(f"bcftools 사용 불가, pysam 사용: {e}")
            lines_region = get_region_variants_pysam(gnomad_gz, regions)
            logger.info(f"영역 내 변이: {len(lines_region)}개 (pysam)")
    finally:
        tmp_bed.unlink(missing_ok=True)

    # rs 변이 (AF 무관)
    lines_rs: List[str] = []
    rs_lines = get_rs_variant_lines_bcftools(gnomad_gz, rs_path)
    if rs_lines is not None:
        lines_rs = rs_lines
        logger.info(f"rs 변이: {len(lines_rs)}개 (bcftools -i)")
    else:
        lines_rs = get_rs_variant_lines_stream(gnomad_gz, rs_set)
        logger.info(f"rs 변이: {len(lines_rs)}개 (스트리밍)")

    merged = merge_variant_lines(lines_region, lines_rs)

    out_path = Path(args.output).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    header = get_vcf_header(gnomad_gz)
    write_vcf(out_path, header, merged)


if __name__ == "__main__":
    main()
