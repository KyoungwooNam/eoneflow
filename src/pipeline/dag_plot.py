"""
YAML 파이프라인 설정의 process/step DAG를 그래프로 시각화한다.

config의 processes[*].steps[*]와 depends_on을 core.py와 동일하게 해석하여
노드(process/step)와 의존 엣지를 구성한 뒤 이미지로 저장한다.

필수 의존성: networkx, matplotlib
    pip install networkx matplotlib

실행 예 (프로젝트 루트에서):
    PYTHONPATH=src python -m pipeline.dag_plot --config yaml/myeloid.yaml --output pipeline_dag.png
실행 예 (src 디렉터리에서):
    python -m pipeline.dag_plot --config ../yaml/myeloid.yaml --output ../pipeline_dag.png

저작자: eoneflow pipeline
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
from typing import Dict, Tuple

import yaml

logger = logging.getLogger(__name__)


def _build_step_to_process(config: dict) -> Dict[str, str]:
    """
    YAML config에서 step 이름 -> process 이름 매핑을 만든다.
    core.NGSPipeline의 step_to_process 구성과 동일한 규칙 사용.
    """
    step_to_process: Dict[str, str] = {}
    for process_cfg in config.get("processes", []):
        process_name = process_cfg.get("name")
        if not process_name:
            continue
        for step_cfg in process_cfg.get("steps", []):
            step_name = step_cfg.get("name")
            if step_name:
                step_to_process[step_name] = process_name
    return step_to_process


def _resolve_dependency(
    dep: str,
    current_process: str,
    step_to_process: Dict[str, str],
) -> Tuple[str, str]:
    """
    depends_on 항목 하나를 (process_name, step_name)으로 해석한다.
    core.NGSPipeline._resolve_dependency와 동일한 규칙.
    """
    if "/" in dep:
        dep_process, dep_step = dep.split("/", 1)
        return dep_process.strip(), dep_step.strip()
    dep_process = step_to_process.get(dep)
    if dep_process:
        return dep_process, dep
    return current_process, dep


def _node_id(process_name: str, step_name: str) -> str:
    """DAG 노드 식별자 (process/step)."""
    return f"{process_name}/{step_name}"


def build_dag(config: dict):  # -> networkx.DiGraph
    """
    config의 processes/steps와 depends_on으로 방향 그래프(DAG)를 만든다.

    Returns:
        networkx.DiGraph: 노드 id는 "process/step", 엣지는 선행 step -> 후행 step.
    """
    try:
        import networkx as nx
    except ImportError:
        raise ImportError(
            "DAG 플롯을 위해 networkx가 필요합니다: pip install networkx"
        ) from None

    step_to_process = _build_step_to_process(config)
    G = nx.DiGraph()

    for process_cfg in config.get("processes", []):
        process_name = process_cfg.get("name")
        if not process_name:
            continue
        for step_cfg in process_cfg.get("steps", []):
            step_name = step_cfg.get("name")
            if not step_name:
                continue
            node = _node_id(process_name, step_name)
            G.add_node(node, process=process_name, step=step_name)

            for dep in step_cfg.get("depends_on") or []:
                dep_process, dep_step = _resolve_dependency(
                    dep.strip(), process_name, step_to_process
                )
                dep_node = _node_id(dep_process, dep_step)
                # 선행 step이 config에 없을 수 있음(다른 YAML 조각 등) — 노드 추가 후 엣지
                if not G.has_node(dep_node):
                    G.add_node(dep_node, process=dep_process, step=dep_step)
                G.add_edge(dep_node, node)

    return G


def _process_order_and_steps(G) -> Tuple[list, Dict[str, list]]:
    """
    config 순서대로 process 목록과, process별 스텝을 (같은 process 내) 위상 순서로 반환.
    """
    import networkx as nx
    # G의 노드에서 process별로 묶기 (config 순서 유지를 위해 G.nodes 반복 순서 사용)
    process_to_nodes: Dict[str, list] = {}
    process_order: list = []
    seen_processes = set()
    for n in G.nodes():
        p = G.nodes[n].get("process", "")
        if not p:
            continue
        if p not in seen_processes:
            seen_processes.add(p)
            process_order.append(p)
        process_to_nodes.setdefault(p, []).append(n)

    # process별 서브그래프로 같은 process 내 위상 정렬
    process_to_steps_ordered: Dict[str, list] = {}
    for p in process_order:
        nodes = process_to_nodes.get(p, [])
        if not nodes:
            process_to_steps_ordered[p] = []
            continue
        sub = G.subgraph(nodes)
        try:
            order = list(nx.topological_sort(sub))
        except nx.NetworkXError:
            order = sorted(nodes)
        process_to_steps_ordered[p] = order

    return process_order, process_to_steps_ordered


def plot_dag(
    G,  # networkx.DiGraph
    output_path: Path,
    *,
    figsize: Tuple[float, float] = (18, 12),
    dpi: int = 150,
    node_size: int = 1400,
    font_size: int = 8,
    process_colors: Dict[str, str] | None = None,
) -> None:
    """
    DAG를 그려 이미지로 저장한다.
    한 프로세스 = 한 행(한 줄), 같은 행에서 스텝은 왼쪽→오른쪽, 의존성은 화살표로 표시.

    Args:
        G: build_dag()로 만든 networkx.DiGraph.
        output_path: 저장할 이미지 경로 (.png, .svg 등).
        figsize: figure 크기 (가로, 세로) 인치.
        dpi: 해상도.
        node_size: 노드 크기.
        font_size: 노드 라벨 폰트 크기.
        process_colors: process 이름별 노드 색 (미지정 시 자동 할당).
    """
    try:
        import matplotlib.pyplot as plt
        import networkx as nx
    except ImportError as e:
        raise ImportError(
            "DAG 플롯을 위해 networkx와 matplotlib이 필요합니다: "
            "pip install networkx matplotlib"
        ) from e

    if G.number_of_nodes() == 0:
        logger.warning("빈 그래프입니다. 이미지를 생성하지 않습니다.")
        return

    process_order, process_to_steps_ordered = _process_order_and_steps(G)
    n_processes = len(process_order)

    # 레이아웃: 한 프로세스 = 한 줄(y), 스텝 = 그 줄에서 왼쪽→오른쪽(x)
    # y: 첫 번째 프로세스가 위에 오도록 (y 큰 값 = 위)
    pos = {}
    for row_idx, process_name in enumerate(process_order):
        steps = process_to_steps_ordered.get(process_name, [])
        y = n_processes - 1 - row_idx  # 첫 프로세스가 위
        for step_idx, node in enumerate(steps):
            pos[node] = (step_idx, y)

    # config에 없던 노드(다른 process 의존으로만 등장)는 해당 process 행 맨 왼쪽에
    for node in G.nodes():
        if node in pos:
            continue
        process_name = G.nodes[node].get("process", "")
        if process_name not in process_order:
            process_order.append(process_name)
            n_processes = len(process_order)
        row_idx = process_order.index(process_name)
        y = n_processes - 1 - row_idx
        # 해당 process의 기존 스텝 개수 기준으로 x 배치 (뒤에 붙이기)
        steps_in_row = [n for n in G.nodes() if G.nodes[n].get("process") == process_name and pos.get(n)]
        max_x = max((pos[n][0] for n in steps_in_row), default=-1)
        pos[node] = (max_x + 1, y)

    # process별 색
    processes = sorted({G.nodes[n].get("process", "") for n in G.nodes() if G.nodes[n].get("process")})
    if process_colors is None:
        palette = [
            "#4E79A7", "#F28E2B", "#E15759", "#76B7B2", "#59A14F",
            "#EDC948", "#B07AA1", "#FF9DA7", "#9C755F", "#BAB0AC",
            "#86BCB6", "#FABFD2", "#B6992D", "#A0CBE8", "#FEBC6A",
        ]
        process_colors = {
            p: palette[i % len(palette)] for i, p in enumerate(processes)
        }
    node_colors = [process_colors.get(G.nodes[n].get("process", ""), "#95A5A6") for n in G.nodes()]

    labels = {n: n.split("/")[-1] if "/" in n else n for n in G.nodes()}

    fig, ax = plt.subplots(figsize=figsize, dpi=dpi)
    fig.patch.set_facecolor("#FAFAFA")
    ax.set_facecolor("#FAFAFA")

    # 엣지(의존성 화살표) — 방향성이 잘 보이도록 화살표 머리 크게
    nx.draw_networkx_edges(
        G,
        pos,
        ax=ax,
        edge_color="#2C3E50",
        alpha=0.85,
        width=2.0,
        arrows=True,
        arrowsize=28,
        arrowstyle="->",
        connectionstyle="arc3,rad=0.12",
    )

    # 노드
    nx.draw_networkx_nodes(
        G,
        pos,
        node_color=node_colors,
        node_size=node_size,
        ax=ax,
        edgecolors="#2C3E50",
        linewidths=1.5,
    )

    nx.draw_networkx_labels(
        G,
        pos,
        labels=labels,
        font_size=font_size,
        font_weight="600",
        font_family="sans-serif",
        ax=ax,
    )

    # 각 행(프로세스) 왼쪽에 process 이름을 서브타이틀처럼 표시
    x_subtitle = min(pos[n][0] for n in pos) - 0.8
    for row_idx, process_name in enumerate(process_order):
        y = n_processes - 1 - row_idx
        ax.text(
            x_subtitle,
            y,
            process_name,
            va="center",
            ha="right",
            fontsize=10,
            color="#5D6D7E",
            fontweight="500",
        )
    ax.set_xlim(x_subtitle - 0.3, max(pos[n][0] for n in pos) + 0.5)

    ax.set_axis_off()
    ax.set_title("Pipeline DAG — One row = one process, Arrows = dependencies", fontsize=14, fontweight="600", pad=16)
    plt.tight_layout()
    plt.savefig(
        output_path,
        bbox_inches="tight",
        dpi=dpi,
        facecolor=fig.get_facecolor(),
        edgecolor="none",
    )
    plt.close()
    logger.info("DAG 플롯 저장: %s", output_path)


def load_config(yaml_path: Path) -> dict:
    """YAML 파일을 로드해 config 딕셔너리를 반환한다."""
    with yaml_path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def main() -> None:
    """CLI: --config YAML 경로, --output 이미지 경로."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
    )
    parser = argparse.ArgumentParser(
        description="YAML 파이프라인 설정의 process/step DAG를 이미지로 그립니다."
    )
    parser.add_argument(
        "--config",
        type=Path,
        required=True,
        help="파이프라인 설정 YAML 경로 (예: yaml/myeloid.yaml)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("pipeline_dag.png"),
        help="저장할 이미지 경로 (기본: pipeline_dag.png)",
    )
    parser.add_argument(
        "--figsize",
        type=str,
        default="16,14",
        help="figure 크기 가로,세로 (기본: 16,14)",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=120,
        help="이미지 DPI (기본: 120)",
    )
    args = parser.parse_args()

    if not args.config.exists():
        logger.error("설정 파일이 없습니다: %s", args.config)
        raise SystemExit(1)

    config = load_config(args.config)
    G = build_dag(config)
    figsize = tuple(float(x) for x in args.figsize.split(","))
    plot_dag(
        G,
        args.output,
        figsize=figsize,
        dpi=args.dpi,
    )


if __name__ == "__main__":
    main()
