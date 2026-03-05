#!/usr/bin/env python3
"""
GATK gnomAD sites VCF 필터링 스크립트 (BAF 계산용)

- AF 0.3 ~ 0.7 구간 SNP 추출 (BAF 추정에 적합)
- BED 안 넣으면 whole genome, --bed 로 넣으면 해당 영역만
- --rs-list: rs로 시작하는 dbSNP ID 목록 파일 → 조건 무관하게 강제 포함
- --gene: 유전자명 지정 시, 조건에 맞는 SNP 중 해당 유전자 내부에 있는 것만 포함 (config의 mane_exon_expanded_bed 사용)

Usage:
  python3 setup_gnomad_af5_filter.py
  python3 setup_gnomad_af5_filter.py --bed target.bed --gene FLT3 --rs-list rs_ids.txt
"""

import argparse
import logging
import os
import subprocess
import yaml
from pathlib import Path
from typing import Set, Tuple

import pysam

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def resolve_project_root(config_path: Path) -> Path:
    """config 파일 경로로부터 project root 결정"""
    if config_path.is_absolute():
        if config_path.parent.name == "src":
            return config_path.parent.parent.resolve()
        return config_path.parent.resolve()
    resolved = Path.cwd() / config_path
    if resolved.parent.name == "src":
        return resolved.parent.parent.resolve()
    return Path.cwd()


def _norm_chrom(c: str) -> str:
    return str(c).replace("chr", "").replace("Chr", "").replace("CHR", "")


def load_rs_set(rs_list_path: Path) -> Set[str]:
    """rs로 시작하는 ID만 수집 (한 줄에 하나 또는 쉼표 구분)"""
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


def load_bed_regions(bed_path: Path) -> Set[Tuple[str, int, int]]:
    """BED에서 (chrom, start, end) 집합. chrom은 _norm_chrom 적용."""
    regions = set()
    with open(bed_path) as f:
        for line in f:
            if line.startswith("#"):
                continue
            parts = line.strip().split("\t")
            if len(parts) < 3:
                continue
            chrom = _norm_chrom(parts[0])
            start = int(parts[1])
            end = int(parts[2])
            regions.add((chrom, start, end))
    return regions


def load_gene_regions(bed_path: Path, gene_name: str) -> Set[Tuple[str, int, int]]:
    """BED에서 gene_name 컬럼(7번째, 1-based)이 gene_name인 행만 (chrom, start, end) 집합."""
    regions = set()
    with open(bed_path) as f:
        for line in f:
            if line.startswith("#"):
                continue
            parts = line.strip().split("\t")
            if len(parts) < 7:
                continue
            if parts[6].strip() != gene_name:
                continue
            chrom = _norm_chrom(parts[0])
            start = int(parts[1])
            end = int(parts[2])
            regions.add((chrom, start, end))
    return regions


def in_regions(chrom: str, pos: int, regions: Set[Tuple[str, int, int]]) -> bool:
    if not regions:
        return True
    c = _norm_chrom(chrom)
    for (rc, start, end) in regions:
        if rc == c and start <= pos < end:
            return True
    return False


def _write_regions_bed(regions: Set[Tuple[str, int, int]], path: Path) -> None:
    """(chrom, start, end) 집합을 BED 파일로 저장 (정렬)."""
    with open(path, "w") as f:
        for (c, start, end) in sorted(regions):
            f.write(f"{c}\t{start}\t{end}\n")


def _run_cmd(cmd: list, use_docker: bool, docker_image: str, ref_parent: Path, uid: int, gid: int) -> bool:
    """도커 여부에 따라 bcftools 등 명령 실행. 실패 시 False."""
    if use_docker and ref_parent:
        full = [
            "docker", "run", "--rm", "--user", f"{uid}:{gid}",
            "-v", f"{ref_parent}:{ref_parent}:rw",
            docker_image,
            *cmd,
        ]
        ret = subprocess.run(full, cwd=ref_parent)
    else:
        ret = subprocess.run(cmd)
    return ret.returncode == 0


def _run_bcftools_view_Ov(
    vcf_gz: Path,
    out_vcf: Path,
    use_docker: bool,
    docker_image: str,
    ref_parent: Path,
    uid: int,
    gid: int,
) -> bool:
    """bcftools view -O v 로 압축 해제 VCF 생성."""
    cmd = ["bcftools", "view", str(vcf_gz), "-O", "v", "-o", str(out_vcf)]
    if use_docker and ref_parent:
        ret = subprocess.run(
            ["docker", "run", "--rm", "--user", f"{uid}:{gid}",
             "-v", f"{ref_parent}:{ref_parent}:rw", docker_image, *cmd],
            cwd=ref_parent,
        )
    else:
        ret = subprocess.run(cmd)
    return ret.returncode == 0


def _get_af(record) -> float:
    """gnomAD VCF INFO/AF에서 AF 값 하나 반환 (multi-allelic이면 첫 allele)."""
    af = record.info.get("AF", None)
    if af is None:
        return None
    if isinstance(af, (list, tuple)):
        af = af[0] if len(af) else None
    try:
        return float(af)
    except (TypeError, ValueError):
        return None


def _run_filter_with_pysam(
    input_vcf: Path,
    output_vcf: Path,
    bed_regions: Set[Tuple[str, int, int]],
    gene_regions: Set[Tuple[str, int, int]],
    gene_requested: bool,
    rs_set: Set[str],
    *,
    use_docker: bool = False,
    docker_image: str = "",
    ref_parent: Path = None,
    uid: int = 0,
    gid: int = 0,
) -> bool:
    """rs_set 강제 포함 + (AF 0.3~0.7 & bed & gene) 조건으로 pysam으로 필터 후 bgzip+index."""
    n_written = 0
    n_rs_force = 0
    tmp_out = output_vcf.parent / (output_vcf.name.replace(".vcf.gz", ".tmp.vcf"))
    try:
        input_path = Path(input_vcf)
        _cleanup_tmp = None
        if input_path.suffix == ".gz" and str(input_path).endswith(".vcf.gz"):
            tmp_in = input_path.parent / (input_path.name.replace(".vcf.gz", "._read.vcf"))
            if not _run_bcftools_view_Ov(input_path, tmp_in, use_docker, docker_image, ref_parent, uid, gid):
                raise RuntimeError("bcftools view -O v (압축 해제) 실패")
            vcf_in = pysam.VariantFile(str(tmp_in))
            _cleanup_tmp = tmp_in
        else:
            vcf_in = pysam.VariantFile(str(input_vcf), index_filename=None)
        vcf_out = pysam.VariantFile(str(tmp_out), "w", header=vcf_in.header)
        for record in vcf_in:
            vid = record.id if record.id else ""
            in_rs = vid in rs_set
            af = _get_af(record)
            af_ok = af is not None and 0.3 <= af <= 0.7
            in_bed = in_regions(record.chrom, record.pos, bed_regions)
            # 유전자 지정했으면 해당 구간 안에 있어야 함; 미지정이면 통과
            in_gene = (not gene_requested) or (
                bool(gene_regions) and in_regions(record.chrom, record.pos, gene_regions)
            )
            include = in_rs or (af_ok and in_bed and in_gene)
            if include:
                vcf_out.write(record)
                n_written += 1
                if in_rs:
                    n_rs_force += 1
        vcf_in.close()
        vcf_out.close()
        if _cleanup_tmp is not None and _cleanup_tmp.exists():
            _cleanup_tmp.unlink(missing_ok=True)
        logger.info(f"pysam 필터: {n_written}개 변이 출력 (rs 강제 포함 {n_rs_force}개)")
    except Exception as e:
        logger.error(f"pysam 필터 실패: {e}", exc_info=True)
        if tmp_out.exists():
            tmp_out.unlink()
        if _cleanup_tmp is not None and _cleanup_tmp.exists():
            _cleanup_tmp.unlink(missing_ok=True)
        return False

    # BGZF 압축 (bcftools view -O z 사용, tabix 인덱스 호환)
    try:
        view_z_cmd = ["bcftools", "view", str(tmp_out), "-O", "z", "-o", str(output_vcf)]
        if use_docker and ref_parent is not None:
            docker_cmd = [
                "docker", "run", "--rm", "--user", f"{uid}:{gid}",
                "-v", f"{ref_parent}:{ref_parent}:rw",
                docker_image,
                *view_z_cmd,
            ]
            ret = subprocess.run(docker_cmd, cwd=ref_parent, capture_output=True, text=True)
        else:
            ret = subprocess.run(view_z_cmd, capture_output=True, text=True)
        if ret.returncode != 0:
            logger.error(f"bcftools view (압축) stderr: {ret.stderr or '(없음)'}")
            raise RuntimeError("bcftools view -O z failed")
    except Exception as e:
        logger.error(f"압축 실패: {e}")
        tmp_out.unlink(missing_ok=True)
        return False
    tmp_out.unlink(missing_ok=True)
    return True


def run_bcftools_filter(
    config_path: str,
    bed_file: Path = None,
    rs_list_path: Path = None,
    gene: str = None,
    force: bool = False,
) -> bool:
    """
    BAF 계산용 gnomAD VCF 필터링: AF 0.3~0.7 SNP. BED 있으면 해당 영역만, 없으면 whole genome.
    rs_list 있으면 해당 ID는 조건 무관 강제 포함. gene 지정 시 해당 유전자 내 SNP만.
    """
    config_file = Path(config_path)
    if not config_file.exists():
        raise FileNotFoundError(f"Config not found: {config_path}")

    with open(config_file, "r") as f:
        config = yaml.safe_load(f)

    project_root = resolve_project_root(config_file)
    reference_dir = project_root / config["reference"]["base_dir"]

    input_rel = config["reference"]["gnomad_vcf_gz_file"]
    output_rel = config["reference"].get("gnomad_baf_vcf_file")
    if not output_rel:
        output_rel = "gatk-best-practices/af-only-gnomad.baf.sites.vcf.gz"
    if output_rel.endswith(".vcf") and not output_rel.endswith(".vcf.gz"):
        output_rel = output_rel + ".gz"

    input_vcf = (reference_dir / input_rel).resolve()
    output_vcf = (reference_dir / output_rel).resolve()

    if not input_vcf.exists():
        raise FileNotFoundError(
            f"입력 VCF가 없습니다: {input_vcf}\n"
            "gatk-best-practices/af-only-gnomad.raw.sites.vcf.gz 를 준비하세요."
        )

    bed_path = None
    if bed_file is not None:
        bed_path = Path(bed_file).resolve()
        if not bed_path.exists():
            raise FileNotFoundError(f"BED 파일이 없습니다: {bed_path}")

    rs_set = set()
    if rs_list_path is not None:
        rp = Path(rs_list_path).resolve()
        if not rp.exists():
            raise FileNotFoundError(f"rs 리스트 파일이 없습니다: {rp}")
        rs_set = load_rs_set(rp)
        logger.info(f"rs 리스트 로드: {len(rs_set)}개 ID (강제 포함)")

    gene_regions = set()
    if gene:
        bed_gene_rel = config["reference"].get("mane_exon_expanded_bed_file") or "refseq/target_genes_mane_expanded.bed"
        gene_bed = (reference_dir / bed_gene_rel).resolve()
        if not gene_bed.exists():
            raise FileNotFoundError(f"유전자 BED가 없습니다: {gene_bed} (--gene 사용 시 필요)")
        gene_regions = load_gene_regions(gene_bed, gene)
        logger.info(f"유전자 {gene} 영역: {len(gene_regions)}개 구간")

    if output_vcf.exists() and not force:
        logger.info(f"출력이 이미 존재합니다 (--force 로 덮어쓰기): {output_vcf}")
        return True

    bcftools_cfg = config["tools"]["bcftools"]
    use_docker = bcftools_cfg.get("use_docker", False)
    docker_image = bcftools_cfg.get("docker_image", "staphb/bcftools:1.23")
    uid, gid = os.getuid(), os.getgid()
    ref_parent = reference_dir.resolve()

    # rs 리스트 또는 유전자 필터가 있으면 pysam으로 처리 (구간 있으면 먼저 bcftools -R로 축소해서 속도 확보)
    use_pysam = bool(rs_set or gene_regions)
    bed_regions = load_bed_regions(bed_path) if bed_path else set()
    if use_pysam:
        if gene and not gene_regions:
            logger.warning(f"유전자 '{gene}'에 해당하는 BED 구간이 없습니다. 조건만 적용합니다.")
        # 유전자 또는 BED 구간이 있으면 먼저 해당 구간만 bcftools -R로 추출 (속도 확보). rs_list는 이 구간 안에 있는 것만 강제 포함됨.
        vcf_to_filter = input_vcf
        temp_subset = output_vcf.parent / "._baf_subset.vcf.gz"
        temp_bed = output_vcf.parent / "._baf_regions.bed"
        regions_to_subset = gene_regions if gene_regions else (bed_regions if bed_regions else None)
        if regions_to_subset:
            _write_regions_bed(regions_to_subset, temp_bed)
            view_r_cmd = [
                "bcftools", "view", "-R", str(temp_bed), str(input_vcf),
                "-O", "z", "-o", str(temp_subset),
            ]
            if use_docker:
                docker_cmd = [
                    "docker", "run", "--rm", "--user", f"{uid}:{gid}",
                    "-v", f"{ref_parent}:{ref_parent}:rw",
                    docker_image,
                    *view_r_cmd,
                ]
                ret = subprocess.run(docker_cmd, cwd=ref_parent)
            else:
                ret = subprocess.run(view_r_cmd, cwd=ref_parent)
            if ret.returncode != 0:
                logger.error("bcftools view -R (구간 추출) 실패.")
                temp_bed.unlink(missing_ok=True)
                return False
            # 서브셋에 인덱스 생성 (pysam이 .vcf.gz를 읽을 때 필요)
            index_subset_cmd = ["bcftools", "index", "-t", str(temp_subset)]
            if use_docker:
                ret = subprocess.run([
                    "docker", "run", "--rm", "--user", f"{uid}:{gid}",
                    "-v", f"{ref_parent}:{ref_parent}:rw",
                    docker_image,
                    *index_subset_cmd,
                ], cwd=ref_parent)
            else:
                ret = subprocess.run(index_subset_cmd)
            if ret.returncode != 0:
                logger.error("bcftools index (서브셋) 실패.")
                temp_bed.unlink(missing_ok=True)
                temp_subset.unlink(missing_ok=True)
                return False
            # 서브셋 레코드 수 확인 (디버깅)
            cnt_cmd = ["bcftools", "view", "-H", str(temp_subset)]
            if use_docker:
                retc = subprocess.run(
                    ["docker", "run", "--rm", "--user", f"{uid}:{gid}",
                     "-v", f"{ref_parent}:{ref_parent}:ro", docker_image, *cnt_cmd],
                    cwd=ref_parent, capture_output=True, text=True
                )
            else:
                retc = subprocess.run(cnt_cmd, capture_output=True, text=True)
            n_subset = len(retc.stdout.strip().splitlines()) if retc.returncode == 0 else 0
            logger.info(f"구간 추출 완료: 서브셋 변이 {n_subset}개")
            vcf_to_filter = temp_subset

        # 서브셋이 있으면 bcftools만 사용 (AF 필터 + 전체에서 rs 추출 후 병합). 없으면 pysam
        if regions_to_subset is not None:
            ok = True
            temp_af = output_vcf.parent / "._baf_af.vcf.gz"
            # TP53(또는 구간) 내 AF 0.3~0.7 (multi-allelic은 첫 번째 ALT의 AF로 판단)
            view_i_cmd = ["bcftools", "view", "-i", "AF>=0.3 && AF<=0.7", str(vcf_to_filter), "-O", "z", "-o", str(temp_af)]
            if not _run_cmd(view_i_cmd, use_docker, docker_image, ref_parent, uid, gid):
                logger.error("bcftools view -i AF 실패")
                ok = False
            else:
                cnt_af_cmd = ["bcftools", "view", "-H", str(temp_af)]
                if use_docker:
                    ra = subprocess.run(
                        ["docker", "run", "--rm", "--user", f"{uid}:{gid}",
                         "-v", f"{ref_parent}:{ref_parent}:ro", docker_image, *cnt_af_cmd],
                        cwd=ref_parent, capture_output=True, text=True
                    )
                else:
                    ra = subprocess.run(cnt_af_cmd, capture_output=True, text=True)
                n_af = len([x for x in (ra.stdout or "").strip().splitlines() if x]) if ra.returncode == 0 else 0
                logger.info(f"구간 내 AF 0.3~0.7 변이: {n_af}개")
            if ok and rs_set and rs_list_path is not None:
                if n_af > 0 and not _run_cmd(["bcftools", "index", "-t", str(temp_af)], use_docker, docker_image, ref_parent, uid, gid):
                    logger.error("bcftools index (temp_af) 실패")
                    ok = False
                temp_rs = output_vcf.parent / "._baf_rs.vcf.gz"
                temp_cat = output_vcf.parent / "._baf_cat.vcf.gz"
                rs_path = Path(rs_list_path).resolve()
                # 도커에서 읽을 수 있도록 ref_parent 안으로 복사 (한 줄에 rs ID 하나만)
                rs_copy = output_vcf.parent / "._baf_rs_list.txt"
                with open(rs_path) as f:
                    ids = [line.strip() for line in f if line.strip().startswith("rs")]
                with open(rs_copy, "w") as f:
                    f.write("\n".join(ids) + "\n")
                rs_path = rs_copy
                view_I_cmd = ["bcftools", "view", "-i", f"ID=@{rs_path}", str(input_vcf), "-O", "z", "-o", str(temp_rs)]
                if not _run_cmd(view_I_cmd, use_docker, docker_image, ref_parent, uid, gid):
                    logger.error("bcftools view -i ID=@rs_list 실패")
                    ok = False
                elif not _run_cmd(["bcftools", "index", "-t", str(temp_rs)], use_docker, docker_image, ref_parent, uid, gid):
                    logger.error("bcftools index (temp_rs) 실패")
                    ok = False
                else:
                    # rs 리스트 중 gnomAD에 존재하는 개수 로그
                    cnt_rs_cmd = ["bcftools", "view", "-H", str(temp_rs)]
                    if use_docker:
                        r = subprocess.run(
                            ["docker", "run", "--rm", "--user", f"{uid}:{gid}",
                             "-v", f"{ref_parent}:{ref_parent}:ro", docker_image, *cnt_rs_cmd],
                            cwd=ref_parent, capture_output=True, text=True
                        )
                    else:
                        r = subprocess.run(cnt_rs_cmd, capture_output=True, text=True)
                    n_rs_found = len([x for x in (r.stdout or "").strip().splitlines() if x]) if r.returncode == 0 else 0
                    logger.info(f"rs 리스트 {len(ids)}개 중 gnomAD에 존재: {n_rs_found}개 (나머지는 참조 VCF에 없음)")
                    if _run_cmd(["bcftools", "concat", "-a", "-D", str(temp_af), str(temp_rs), "-O", "z", "-o", str(temp_cat)], use_docker, docker_image, ref_parent, uid, gid):
                        if _run_cmd(["bcftools", "sort", str(temp_cat), "-O", "z", "-o", str(output_vcf)], use_docker, docker_image, ref_parent, uid, gid):
                            ok = True
                        else:
                            logger.error("bcftools sort 실패")
                            ok = False
                    else:
                        logger.error("bcftools concat 실패")
                        ok = False
                for f in (temp_af, temp_rs, temp_cat):
                    f.unlink(missing_ok=True)
                rs_copy.unlink(missing_ok=True)
            elif ok:
                if _run_cmd(["bcftools", "sort", str(temp_af), "-O", "z", "-o", str(output_vcf)], use_docker, docker_image, ref_parent, uid, gid):
                    ok = True
                else:
                    logger.error("bcftools sort 실패")
                    ok = False
                temp_af.unlink(missing_ok=True)
        else:
            try:
                ok = _run_filter_with_pysam(
                    vcf_to_filter, output_vcf, bed_regions, gene_regions, bool(gene), rs_set,
                    use_docker=use_docker,
                    docker_image=docker_image,
                    ref_parent=ref_parent,
                    uid=uid,
                    gid=gid,
                )
            finally:
                if vcf_to_filter != input_vcf:
                    if temp_subset.exists():
                        temp_subset.unlink(missing_ok=True)
                    Path(str(temp_subset) + ".tbi").unlink(missing_ok=True)
        if regions_to_subset is not None:
            temp_bed.unlink(missing_ok=True)
            if temp_subset.exists():
                temp_subset.unlink(missing_ok=True)
            Path(str(temp_subset) + ".tbi").unlink(missing_ok=True)
        if not ok:
            return False
        index_cmd = ["bcftools", "index", "-t", str(output_vcf)]
        if use_docker:
            docker_cmd = [
                "docker", "run", "--rm", "--user", f"{uid}:{gid}",
                "-v", f"{ref_parent}:{ref_parent}:rw",
                docker_image,
                *index_cmd,
            ]
            ret = subprocess.run(docker_cmd, cwd=ref_parent)
        else:
            ret = subprocess.run(index_cmd, cwd=ref_parent)
        if ret.returncode != 0:
            logger.error("bcftools index failed.")
            return False
        # 최종 변이 개수
        cnt_final = ["bcftools", "view", "-H", str(output_vcf)]
        if use_docker:
            rf = subprocess.run(
                ["docker", "run", "--rm", "--user", f"{uid}:{gid}",
                 "-v", f"{ref_parent}:{ref_parent}:ro", docker_image, *cnt_final],
                cwd=ref_parent, capture_output=True, text=True
            )
        else:
            rf = subprocess.run(cnt_final, capture_output=True, text=True)
        n_final = len([x for x in (rf.stdout or "").strip().splitlines() if x]) if rf.returncode == 0 else 0
        logger.info(f"Done: {output_vcf} (and .tbi) — 총 변이 {n_final}개")
        return True

    # 기존: bcftools만 사용
    logger.info(f"Project root: {project_root}")
    logger.info(f"Reference dir: {ref_parent}")
    logger.info(f"Input:  {input_vcf}")
    logger.info(f"Output: {output_vcf}")
    if bed_path:
        logger.info(f"BED:   {bed_path} (타겟 패널만)")
    else:
        logger.info("BED:   없음 (whole genome)")
    logger.info("Filter: AF>=0.3 && AF<=0.7")

    view_cmd = [
        "bcftools", "view",
        "-i", "AF>=0.3 && AF<=0.7",
        str(input_vcf),
        "-O", "z", "-o", str(output_vcf),
    ]
    if bed_path:
        view_cmd.insert(2, "-R")
        view_cmd.insert(3, str(bed_path))

    if use_docker:
        docker_cmd = [
            "docker", "run", "--rm", "--user", f"{uid}:{gid}",
            "-v", f"{ref_parent}:{ref_parent}:rw",
            docker_image,
            *view_cmd,
        ]
        if bed_path and not str(bed_path).startswith(str(ref_parent)):
            docker_cmd = [
                "docker", "run", "--rm", "--user", f"{uid}:{gid}",
                "-v", f"{ref_parent}:{ref_parent}:rw",
                "-v", f"{bed_path.parent}:{bed_path.parent}:ro",
                docker_image,
                *view_cmd,
            ]
        logger.info("Running: bcftools view (via Docker)")
        ret = subprocess.run(docker_cmd, cwd=ref_parent)
    else:
        logger.info("Running: bcftools view")
        ret = subprocess.run(view_cmd, cwd=ref_parent)

    if ret.returncode != 0:
        logger.error("bcftools view failed.")
        return False

    index_cmd = ["bcftools", "index", "-t", str(output_vcf)]
    if use_docker:
        docker_cmd = [
            "docker", "run", "--rm", "--user", f"{uid}:{gid}",
            "-v", f"{ref_parent}:{ref_parent}:rw",
            docker_image,
            *index_cmd,
        ]
        logger.info("Running: bcftools index (via Docker)")
        ret = subprocess.run(docker_cmd, cwd=ref_parent)
    else:
        logger.info("Running: bcftools index -t")
        ret = subprocess.run(index_cmd, cwd=ref_parent)

    if ret.returncode != 0:
        logger.error("bcftools index failed.")
        return False

    logger.info(f"Done: {output_vcf} (and .tbi)")
    return True


def main():
    parser = argparse.ArgumentParser(
        description="BAF 계산용 gnomAD SNP 필터: AF 0.3~0.7, target BED 내만 (config.yaml 기준)",
    )
    parser.add_argument(
        "--config",
        type=str,
        default="config.yaml",
        help="config.yaml 경로",
    )
    parser.add_argument(
        "--bed",
        type=str,
        default=None,
        help="BED 파일 경로. 없으면 whole genome",
    )
    parser.add_argument(
        "--rs-list",
        type=str,
        default=None,
        dest="rs_list",
        help="rs로 시작하는 dbSNP ID 목록 파일 (한 줄에 하나 또는 쉼표 구분). 이 ID는 조건 무관 강제 포함",
    )
    parser.add_argument(
        "--gene",
        type=str,
        default=None,
        help="유전자명 (예: FLT3). 지정 시 조건에 맞는 SNP 중 이 유전자 내부에 있는 것만 포함 (config의 mane_exon_expanded_bed 사용)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="출력 파일이 있어도 덮어쓰기",
    )
    args = parser.parse_args()

    config_path = Path(args.config)
    if not config_path.is_absolute() and not config_path.exists():
        alt = Path(__file__).resolve().parent / "config.yaml"
        config_path = alt if alt.exists() else Path.cwd() / args.config

    bed_path = Path(args.bed) if args.bed else None
    rs_list_path = Path(args.rs_list) if args.rs_list else None
    run_bcftools_filter(
        str(config_path),
        bed_file=bed_path,
        rs_list_path=rs_list_path,
        gene=args.gene,
        force=args.force,
    )


if __name__ == "__main__":
    main()
