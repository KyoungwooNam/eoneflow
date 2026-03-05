#!/usr/bin/env python3
"""
특정 유전자의 depth와 유전자 구조를 Plotly로 그리는 스크립트.

Author: eoneflow pipeline user

기능:
- long_range_depth.txt (chrom, pos, depth; 탭 구분, 헤더 없음)
- GTF 파일 (표준 GTF, attribute에 gene_name 포함 가정)
- gene_name 하나만 입력하면:
  1) GTF에서 해당 gene_name의 염색체, 시작, 끝 좌표를 자동으로 찾고
  2) (옵션) padding 만큼 앞뒤로 확장한 구간에 대해
  3) 상단: depth line plot
  4) 하단: exon 기반 유전자 구조 subplot
  를 Plotly HTML로 저장한다.
"""

import argparse
import gzip
import logging
from pathlib import Path
from typing import List, Tuple, Optional, Dict, TextIO

import plotly.graph_objects as go
from plotly.subplots import make_subplots

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def _open_maybe_gzip(file_path: Path) -> TextIO:
    """일반 텍스트 또는 gzip 압축(.gz) 파일을 자동으로 텍스트 모드로 연다.

    Args:
        file_path: 입력 파일 경로.

    Returns:
        TextIO: 텍스트 읽기용 파일 객체.
    """
    if str(file_path).endswith(".gz"):
        return gzip.open(file_path, "rt", encoding="utf-8", errors="ignore")
    return file_path.open("r", encoding="utf-8", errors="ignore")


def parse_args() -> argparse.Namespace:
    """커맨드라인 인자를 파싱한다.

    두 가지 모드가 있다.
    1) gene 모드: --gene-name 으로 유전자 이름만 주고, 위치는 GTF에서 자동 검색
    2) region 모드: --chrom, --start, --end 로 구간을 직접 지정

    Returns:
        argparse.Namespace: 파싱된 인자 객체.
    """
    parser = argparse.ArgumentParser(
        description=(
            "Plot depth and gene structure.\n"
            "Either provide --gene-name, or provide --chrom/--start/--end."
        )
    )
    parser.add_argument(
        "--depth-file",
        type=str,
        required=True,
        help="long_range_depth.txt 경로 (chrom, pos, depth; 탭 구분, 헤더 없음)",
    )
    parser.add_argument(
        "--gtf-file",
        type=str,
        required=True,
        help="GTF 파일 경로 (gene_name attribute 포함)",
    )
    parser.add_argument(
        "--gene-name",
        type=str,
        required=False,
        help="타겟 gene_name (GTF attribute의 gene_name 값)",
    )
    parser.add_argument(
        "--chrom",
        type=str,
        required=False,
        help="region 모드용 염색체 (예: 1, chr1; depth/gtf와 동일 포맷)",
    )
    parser.add_argument(
        "--start",
        type=int,
        required=False,
        help="region 모드용 시작 위치 (1-based, inclusive)",
    )
    parser.add_argument(
        "--end",
        type=int,
        required=False,
        help="region 모드용 끝 위치 (1-based, inclusive)",
    )
    parser.add_argument(
        "--padding",
        type=int,
        default=0,
        help="유전자/구간 앞뒤로 확장할 bp 길이 (기본 0)",
    )
    parser.add_argument(
        "--output-html",
        type=str,
        required=True,
        help="출력 Plotly HTML 파일 경로",
    )

    args = parser.parse_args()

    has_gene = bool(args.gene_name)
    has_region = args.chrom is not None and args.start is not None and args.end is not None

    if not has_gene and not has_region:
        parser.error(
            "Either --gene-name or (--chrom, --start, --end) must be provided."
        )

    return args


def load_depth_region(
    depth_path: Path,
    chrom: str,
    start: int,
    end: int,
) -> Tuple[List[int], List[int]]:
    """depth 파일에서 특정 염색체 구간의 depth 값만 스트리밍 방식으로 로드한다.

    Args:
        depth_path: long_range_depth.txt 파일 경로.
        chrom: 타겟 염색체 (파일과 동일한 표기 사용).
        start: 시작 위치 (inclusive).
        end: 끝 위치 (inclusive).

    Returns:
        tuple[list[int], list[int]]: (positions, depths).
    """
    positions: List[int] = []
    depths: List[int] = []

    logger.info(
        "Loading depth region: %s:%d-%d from %s",
        chrom,
        start,
        end,
        depth_path,
    )

    with depth_path.open("r") as handle:
        for line in handle:
            # depth 파일이 매우 클 수 있으므로 한 줄씩 처리한다.
            line = line.strip()
            if not line:
                continue
            fields = line.split("\t")
            if len(fields) < 3:
                continue

            d_chrom, d_pos_str, d_depth_str = fields[0], fields[1], fields[2]

            if d_chrom != chrom:
                continue

            try:
                pos = int(d_pos_str)
                depth = int(d_depth_str)
            except ValueError:
                # 숫자가 아닌 경우는 스킵
                continue

            if pos < start or pos > end:
                continue

            positions.append(pos)
            depths.append(depth)

    if not positions:
        logger.warning(
            "No depth records found in region %s:%d-%d", chrom, start, end
        )

    return positions, depths


def map_depth_chromosome(gtf_chrom: str, depth_path: Path) -> str:
    """GTF에서 얻은 염색체 이름을 depth 파일의 염색체 표기와 맞추어 변환한다.

    depth 파일의 chrom 컬럼 집합을 일부 샘플링하여 다음 순서로 매칭을 시도한다.

    1) gtf_chrom 그대로 존재하면 그대로 사용
    2) gtf_chrom이 'chr'로 시작하면, 'chr'를 뗀 값이 depth에 존재하면 그 값 사용
    3) gtf_chrom 앞에 'chr'를 붙인 값이 depth에 존재하면 그 값 사용
    4) 그 외에는 gtf_chrom을 그대로 반환 (경고 로그 출력)

    Args:
        gtf_chrom: GTF에서 얻은 염색체 이름.
        depth_path: depth 파일 경로.

    Returns:
        str: depth 파일에서 사용할 염색체 이름.
    """
    target_candidates = {gtf_chrom}
    if gtf_chrom.startswith("chr"):
        target_candidates.add(gtf_chrom[3:])
    else:
        target_candidates.add(f"chr{gtf_chrom}")

    seen_chroms: set[str] = set()

    try:
        with depth_path.open("r", encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                fields = line.split("\t")
                if not fields:
                    continue
                d_chrom = fields[0]
                seen_chroms.add(d_chrom)
                if d_chrom in target_candidates:
                    if d_chrom != gtf_chrom:
                        logger.info(
                            "Mapping chromosome %s (GTF) -> %s (depth)", gtf_chrom, d_chrom
                        )
                    return d_chrom
    except FileNotFoundError:
        logger.warning("Depth file not found while mapping chromosome: %s", depth_path)
        return gtf_chrom

    if not seen_chroms:
        logger.warning(
            "Could not detect chromosome names from depth file: %s. "
            "Using GTF chromosome as-is: %s",
            depth_path,
            gtf_chrom,
        )
        return gtf_chrom

    logger.warning(
        "Chromosome %s (from GTF) not found in depth chromosomes %s. Using %s as-is.",
        gtf_chrom,
        sorted(seen_chroms),
        gtf_chrom,
    )
    return gtf_chrom


def _parse_gtf_attributes(attr_field: str) -> Dict[str, str]:
    """GTF attribute 필드를 dict로 파싱한다.

    Args:
        attr_field: GTF 9번째 컬럼 문자열.

    Returns:
        dict[str, str]: attribute key-value 매핑.
    """
    attrs: Dict[str, str] = {}
    # 예: 'gene_id "ENSG..."; transcript_id "ENST..."; gene_name "TP53";'
    for item in attr_field.strip().split(";"):
        item = item.strip()
        if not item:
            continue
        if " " not in item:
            continue
        key, value = item.split(" ", 1)
        value = value.strip().strip('"')
        attrs[key] = value
    return attrs


def find_gene_region_from_gtf(
    gtf_path: Path,
    gene_name: str,
) -> Tuple[str, int, int]:
    """GTF에서 주어진 gene_name의 전체 유전자 범위를 찾는다.

    우선 feature == "gene" 인 레코드를 우선적으로 사용하고,
    없으면 해당 gene_name의 모든 exon을 모아 최소 start~최대 end를 사용한다.

    Args:
        gtf_path: GTF 파일 경로.
        gene_name: 타겟 gene_name.

    Returns:
        tuple[str, int, int]: (chrom, start, end)

    Raises:
        ValueError: 해당 gene_name을 찾지 못한 경우.
    """
    logger.info("Searching gene region for gene_name=%s in %s", gene_name, gtf_path)

    gene_entries: list[Tuple[str, int, int]] = []
    exon_entries: list[Tuple[str, int, int]] = []

    with _open_maybe_gzip(gtf_path) as handle:
        for line in handle:
            if not line or line.startswith("#"):
                continue
            fields = line.strip().split("\t")
            if len(fields) < 9:
                continue

            g_chrom, _source, feature, g_start_str, g_end_str, _score, _strand, _frame, attrs_str = fields
            attrs = _parse_gtf_attributes(attrs_str)
            g_name = attrs.get("gene_name") or attrs.get("gene_id")
            if g_name != gene_name:
                continue

            try:
                g_start = int(g_start_str)
                g_end = int(g_end_str)
            except ValueError:
                continue

            if feature.lower() == "gene":
                gene_entries.append((g_chrom, g_start, g_end))
            elif feature.lower() == "exon":
                exon_entries.append((g_chrom, g_start, g_end))

    if gene_entries:
        chroms = {c for c, _, _ in gene_entries}
        if len(chroms) > 1:
            logger.warning(
                "Gene %s found on multiple chromosomes in 'gene' entries: %s. "
                "Using the first chromosome.",
                gene_name,
                chroms,
            )
        chrom = gene_entries[0][0]
        starts = [s for c, s, _ in gene_entries if c == chrom]
        ends = [e for c, _, e in gene_entries if c == chrom]
        gene_start = min(starts)
        gene_end = max(ends)
        logger.info(
            "Gene region from 'gene' feature: %s:%d-%d", chrom, gene_start, gene_end
        )
        return chrom, gene_start, gene_end

    if exon_entries:
        chroms = {c for c, _, _ in exon_entries}
        if len(chroms) > 1:
            logger.warning(
                "Gene %s found on multiple chromosomes in exon entries: %s. "
                "Using the first chromosome.",
                gene_name,
                chroms,
            )
        chrom = exon_entries[0][0]
        starts = [s for c, s, _ in exon_entries if c == chrom]
        ends = [e for c, _, e in exon_entries if c == chrom]
        gene_start = min(starts)
        gene_end = max(ends)
        logger.info(
            "Gene region from exon features: %s:%d-%d", chrom, gene_start, gene_end
        )
        return chrom, gene_start, gene_end

    raise ValueError(f"Gene '{gene_name}' not found in GTF: {gtf_path}")


def load_gene_exons(
    gtf_path: Path,
    chrom: str,
    start: int,
    end: int,
    gene_name: str,
) -> List[Tuple[int, int, Optional[str]]]:
    """GTF에서 특정 유전자의 exon 정보를 읽어온다.

    Args:
        gtf_path: GTF 파일 경로.
        chrom: 타겟 염색체.
        start: 타겟 구간 시작 위치.
        end: 타겟 구간 끝 위치.
        gene_name: 타겟 유전자 이름 (gene_name attribute와 매칭).

    Returns:
        list[tuple[int, int, Optional[str]]]: (exon_start, exon_end, transcript_id) 리스트.
    """
    exons: List[Tuple[int, int, Optional[str]]] = []

    logger.info(
        "Loading exons for gene %s in region %s:%d-%d from %s",
        gene_name,
        chrom,
        start,
        end,
        gtf_path,
    )

    with _open_maybe_gzip(gtf_path) as handle:
        for line in handle:
            if not line or line.startswith("#"):
                continue
            fields = line.strip().split("\t")
            if len(fields) < 9:
                continue

            g_chrom, _source, feature, g_start_str, g_end_str, _score, _strand, _frame, attrs_str = fields

            if g_chrom != chrom:
                continue

            if feature.lower() != "exon":
                continue

            try:
                g_start = int(g_start_str)
                g_end = int(g_end_str)
            except ValueError:
                continue

            # 유전자 전체 범위와 어느 정도 겹치면 포함
            if g_end < start or g_start > end:
                continue

            attrs = _parse_gtf_attributes(attrs_str)
            g_name = attrs.get("gene_name") or attrs.get("gene_id")
            if g_name != gene_name:
                continue

            transcript_id = attrs.get("transcript_id")
            exons.append((g_start, g_end, transcript_id))

    if not exons:
        logger.warning(
            "No exons found for gene %s in region %s:%d-%d",
            gene_name,
            chrom,
            start,
            end,
        )

    # 시작 위치 기준으로 정렬
    exons.sort(key=lambda x: x[0])
    return exons


def load_region_exons(
    gtf_path: Path,
    chrom: str,
    start: int,
    end: int,
) -> List[Tuple[int, int, Optional[str]]]:
    """GTF에서 특정 염색체 구간에 걸친 모든 gene들의 exon 정보를 읽어온다.

    transcript별로 구분하기 위해 label을 "gene_name|transcript_id" 형태로 합쳐
    transcript_id 자리(세 번째 필드)에 넣어 반환한다.

    Args:
        gtf_path: GTF 파일 경로.
        chrom: 타겟 염색체.
        start: 타겟 구간 시작 위치.
        end: 타겟 구간 끝 위치.

    Returns:
        list[tuple[int, int, Optional[str]]]: (exon_start, exon_end, label) 리스트.
            label은 "GENE|TRANSCRIPT" 형태 (transcript_id가 없으면 GENE만).
    """
    exons: List[Tuple[int, int, Optional[str]]] = []

    logger.info(
        "Loading all exons in region %s:%d-%d from %s",
        chrom,
        start,
        end,
        gtf_path,
    )

    with _open_maybe_gzip(gtf_path) as handle:
        for line in handle:
            if not line or line.startswith("#"):
                continue
            fields = line.strip().split("\t")
            if len(fields) < 9:
                continue

            g_chrom, _source, feature, g_start_str, g_end_str, _score, _strand, _frame, attrs_str = fields

            if g_chrom != chrom:
                continue

            if feature.lower() != "exon":
                continue

            try:
                g_start = int(g_start_str)
                g_end = int(g_end_str)
            except ValueError:
                continue

            if g_end < start or g_start > end:
                continue

            attrs = _parse_gtf_attributes(attrs_str)
            gene_name = attrs.get("gene_name") or attrs.get("gene_id") or "GENE"
            transcript_id = attrs.get("transcript_id") or ""
            label = f"{gene_name}|{transcript_id}" if transcript_id else gene_name

            exons.append((g_start, g_end, label))

    if not exons:
        logger.warning(
            "No exons found in region %s:%d-%d for any gene",
            chrom,
            start,
            end,
        )

    exons.sort(key=lambda x: x[0])
    return exons


def build_figure(
    chrom: str,
    start: int,
    end: int,
    gene_name: str,
    positions: List[int],
    depths: List[int],
    exons: List[Tuple[int, int, Optional[str]]],
) -> go.Figure:
    """depth와 유전자 구조를 2-row subplot으로 그리는 Plotly Figure를 생성한다.

    Args:
        chrom: 염색체 이름.
        start: 시작 위치.
        end: 끝 위치.
        gene_name: 유전자 이름.
        positions: depth x축 좌표(위치).
        depths: depth 값.
        exons: (exon_start, exon_end, transcript_id) 리스트.

    Returns:
        plotly.graph_objects.Figure: 완성된 Figure.
    """
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        row_heights=[0.7, 0.3],
        vertical_spacing=0.05,
        subplot_titles=(
            f"Depth: {chrom}:{start}-{end}",
            f"Gene structure: {gene_name}",
        ),
    )

    # 1. 상단 depth line + 면적(fill) plot
    if positions and depths:
        fig.add_trace(
            go.Scatter(
                x=positions,
                y=depths,
                mode="lines",
                name="Depth",
                line=dict(color="steelblue", width=1),
                fill="tozeroy",
                fillcolor="rgba(70, 130, 180, 0.4)",  # steelblue with alpha
            ),
            row=1,
            col=1,
        )

    # 2. 하단 gene structure (transcript별 exon / intron 구분)
    # transcript_id 별로 별도 row(y값)에 exon/intron 구조를 그린다.
    per_tx_exons: Dict[str, List[Tuple[int, int]]] = {}
    for exon_start, exon_end, transcript_id in exons:
        if exon_start > exon_end:
            exon_start, exon_end = exon_end, exon_start
        t_id = transcript_id or "tx"
        per_tx_exons.setdefault(t_id, []).append((exon_start, exon_end))

    transcript_to_y: Dict[str, float] = {}
    current_y = 1.0

    for t_id, exon_list in sorted(per_tx_exons.items(), key=lambda kv: kv[0]):
        # transcript별 y 위치 할당
        y_val = current_y
        transcript_to_y[t_id] = y_val
        current_y += 1.0

        if not exon_list:
            continue

        # transcript 내부에서만 exon 병합 (겹치는 exon 구간은 하나로)
        exon_list_sorted = sorted(exon_list, key=lambda x: x[0])
        merged: List[Tuple[int, int]] = []
        cur_start, cur_end = exon_list_sorted[0]
        for s, e in exon_list_sorted[1:]:
            if s <= cur_end:
                cur_end = max(cur_end, e)
            else:
                merged.append((cur_start, cur_end))
                cur_start, cur_end = s, e
        merged.append((cur_start, cur_end))

        exon_x: List[int] = []
        exon_y: List[float] = []
        exon_text: List[str] = []
        intron_x: List[int] = []
        intron_y: List[float] = []

        # exon: 굵은 주황색, hover 시 "transcript: exon N" 표시
        for idx, (exon_start, exon_end) in enumerate(merged, start=1):
            label = f"{t_id}: exon {idx}"
            exon_x.extend([exon_start, exon_end, None])
            exon_y.extend([y_val, y_val, None])
            exon_text.extend([label, label, None])

        # intron: 인접 exon 사이 얇은 회색 선
        for (s1, e1), (s2, e2) in zip(merged[:-1], merged[1:]):
            intron_start = e1
            intron_end = s2
            if intron_end <= intron_start:
                continue
            intron_x.extend([intron_start, intron_end, None])
            intron_y.extend([y_val, y_val, None])

        if exon_x:
            fig.add_trace(
                go.Scatter(
                    x=exon_x,
                    y=exon_y,
                    mode="lines",
                    line=dict(width=8, color="darkorange"),
                    name=f"exon ({t_id})",
                    text=exon_text,
                    hovertemplate="%{text}<extra></extra>",
                    showlegend=False,
                ),
                row=2,
                col=1,
            )

        if intron_x:
            fig.add_trace(
                go.Scatter(
                    x=intron_x,
                    y=intron_y,
                    mode="lines",
                    line=dict(width=2, color="gray"),
                    name=f"intron ({t_id})",
                    hoverinfo="skip",
                    showlegend=False,
                ),
                row=2,
                col=1,
            )

    fig.update_xaxes(title_text=f"Genomic position ({chrom})", row=2, col=1)
    fig.update_yaxes(title_text="Depth", row=1, col=1)
    fig.update_yaxes(title_text="Transcript", row=2, col=1, showticklabels=False)

    fig.update_layout(
        title=f"{gene_name} depth and structure: {chrom}:{start}-{end}",
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )

    return fig


def main() -> None:
    """메인 엔트리 포인트."""
    args = parse_args()

    depth_path = Path(args.depth_file)
    gtf_path = Path(args.gtf_file)
    output_path = Path(args.output_html)
    gene_name = args.gene_name
    padding = max(0, args.padding)

    if not depth_path.exists():
        raise FileNotFoundError(f"Depth file not found: {depth_path}")
    if not gtf_path.exists():
        raise FileNotFoundError(f"GTF file not found: {gtf_path}")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    has_gene = bool(gene_name)
    has_region = args.chrom is not None and args.start is not None and args.end is not None

    if has_gene:
        # gene 모드: GTF에서 유전자 위치를 찾고, 그 주변을 확장
        chrom, gene_start, gene_end = find_gene_region_from_gtf(gtf_path, gene_name)
        depth_chrom = map_depth_chromosome(chrom, depth_path)

        gene_len = max(1, gene_end - gene_start + 1)
        flank = int(gene_len * 0.05) + padding
        region_start = max(1, gene_start - flank)
        region_end = gene_end + flank

        logger.info(
            "Target region (gene mode, with padding): %s:%d-%d (gene %s, gene body %d-%d)",
            chrom,
            region_start,
            region_end,
            gene_name,
            gene_start,
            gene_end,
        )

        positions, depths = load_depth_region(depth_path, depth_chrom, region_start, region_end)
        exons = load_gene_exons(gtf_path, chrom, region_start, region_end, gene_name)

        fig = build_figure(
            chrom=chrom,
            start=region_start,
            end=region_end,
            gene_name=gene_name,
            positions=positions,
            depths=depths,
            exons=exons,
        )
    else:
        # region 모드: 사용자가 준 chr/start/end 기준으로, 해당 영역에 걸친
        # 모든 gene들의 exon 구조를 그린다.
        chrom = args.chrom
        if chrom is None or args.start is None or args.end is None:
            raise ValueError("Region mode requires --chrom, --start, and --end.")

        base_start = int(args.start)
        base_end = int(args.end)
        if base_end < base_start:
            base_start, base_end = base_end, base_start

        region_len = max(1, base_end - base_start + 1)
        flank = int(region_len * 0.05) + padding
        region_start = max(1, base_start - flank)
        region_end = base_end + flank

        depth_chrom = map_depth_chromosome(chrom, depth_path)

        logger.info(
            "Target region (region mode, with padding): %s:%d-%d (input %d-%d)",
            chrom,
            region_start,
            region_end,
            base_start,
            base_end,
        )

        positions, depths = load_depth_region(depth_path, depth_chrom, region_start, region_end)
        exons = load_region_exons(gtf_path, chrom, region_start, region_end)

        region_label = f"{chrom}:{base_start}-{base_end}"
        fig = build_figure(
            chrom=chrom,
            start=region_start,
            end=region_end,
            gene_name=region_label,
            positions=positions,
            depths=depths,
            exons=exons,
        )

    logger.info("Writing Plotly HTML to %s", output_path)
    fig.write_html(str(output_path))
    logger.info("Done.")


if __name__ == "__main__":
    main()
