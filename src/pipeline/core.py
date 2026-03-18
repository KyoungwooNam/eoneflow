"""
Pipeline core: YAML 기반 DAG 실행, SLURM/Apptainer 스크립트 생성·제출.

NGSPipeline 클래스가 정의되어 있으며, 패키지 외부에서는 `from pipeline import NGSPipeline` 로 사용.
"""

from csv import QUOTE_NONNUMERIC
import logging
import asyncio
import re
import shlex
import subprocess
from pathlib import Path
from typing import Dict, Any, Optional, Sequence
from datetime import datetime
import time

logger = logging.getLogger(__name__)


class NGSPipeline:
    """YAML 설정과 run_dir 기준으로 process/step DAG를 실행하는 파이프라인 러너."""

    def __init__(self, config: dict, run_dir: str, dry_run: bool = False):
        """
        Initialize pipeline

        Args:
            config: Pipeline configuration dictionary (YAML 로드 결과)
            run_dir: Run directory containing input FastQ files (e.g., 99.fastq/)
                     Output files will be created in process-specific subdirectories
            dry_run: True면 SLURM 제출(sbatch) 없이 스크립트만 생성한다.
        """
        self.config = config
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.dry_run = dry_run
        # project_root는 현재 파이썬 스크립트 위치 기준으로 계산
        self.project_root = Path(__file__).resolve().parents[2]

        self.timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.execution_timestamp = str(self.config.get("execution_timestamp", self.timestamp))

        self.process_dict = {x['name'][:2]: x['name'] for x in self.config['processes']}
        self.step_to_process: Dict[str, str] = {}
        for process_cfg in self.config.get("processes", []):
            process_name = process_cfg.get("name")
            for step_cfg in process_cfg.get("steps", []):
                step_name = step_cfg.get("name")
                if step_name:
                    self.step_to_process[step_name] = process_name
        self.batch_processes = {
            p["name"] for p in self.config.get("processes", [])
            if p.get("strategy") == "batch"
        }
        self._initialize_settings()

    def _initialize_settings(self) -> None:
        """
        YAML에서 공통 실행 설정을 읽어 container/scheduler 기본값을 초기화한다.
        """
        settings_cfg = dict(self.config.get("settings", {}))
        scheduler_raw = str(settings_cfg.get("scheduler", "slurm")).strip().lower()
        container_raw = str(settings_cfg.get("container", "apptainer")).strip().lower()

        scheduler_aliases = {
            "slurm": "slurm",
        }
        container_aliases = {
            "apptainer": "apptainer",
            "singularity": "apptainer",
        }
        self.scheduler = scheduler_aliases.get(scheduler_raw, scheduler_raw)
        self.container_runtime = container_aliases.get(container_raw, container_raw)

        scheduler_cfg = dict(self.config.get(self.scheduler, {}))
        self.slurm_defaults: Dict[str, Any] = {
            **scheduler_cfg,
            "partition": settings_cfg.get("partition", scheduler_cfg.get("partition")),
            "nodelist": settings_cfg.get("nodelist", scheduler_cfg.get("nodelist")),
            "mem": settings_cfg.get("memory", scheduler_cfg.get("mem")),
            "cpus-per-task": settings_cfg.get("threads", scheduler_cfg.get("cpus-per-task")),
        }
        self.slurm_defaults = {
            key: value for key, value in self.slurm_defaults.items()
            if value is not None and value != ""
        }
        self.slurm_defaults.setdefault("chdir", str(self.run_dir.resolve()))
        self.image_registry: Dict[str, str] = dict(self.config.get("images", {}))
        self.sif_cache: Path = self.project_root / "sif" / "cache"
        self.service_name = self.config['version']['name']

        runtime_cfg = dict(self.config.get(self.container_runtime, {}))
        binds = [
            f"{self.run_dir.resolve()}:{self.run_dir.resolve()}",
            f"{self.project_root.resolve()}/service/{self.service_name}/reference:{self.project_root.resolve()}/service/{self.service_name}/reference",
        ]
        binds.extend(runtime_cfg.get("binds", []))
        # 중복 제거 (순서 유지)
        binds = list(dict.fromkeys([str(item) for item in binds if item]))
        extra_args = list(runtime_cfg.get("extra_args", []))
        if "--cleanenv" not in extra_args:
            extra_args.insert(0, "--cleanenv")

        self.apptainer_container_defaults: Dict[str, Any] = {
            "binds": binds,
            "extra_args": extra_args,
            "env": dict(runtime_cfg.get("env", {})),
        }

    def _create_apptainer_slurm_script(
        self,
        job_name: str,
        script_path: Path,
        image: str,
        command: Sequence[str],
        slurm_overrides: Optional[Dict[str, Any]] = None,
        container_overrides: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Apptainer 실행용 SLURM 스크립트를 생성한다."""
        if self.scheduler != "slurm":
            raise ValueError(f"Unsupported scheduler: {self.scheduler}")
        if self.container_runtime != "apptainer":
            raise ValueError(f"Unsupported container runtime: {self.container_runtime}")

        if not command:
            raise ValueError("command must not be empty")

        slurm_cfg = dict(self.slurm_defaults or {})
        if slurm_overrides:
            slurm_cfg.update(slurm_overrides)

        image_uri = self.image_registry.get(image, image)

        container_cfg = dict(self.apptainer_container_defaults or {})
        if container_overrides:
            for key in ("binds", "extra_args"):
                container_cfg.setdefault(key, [])
                container_cfg[key] = list(container_cfg[key]) + list(container_overrides.get(key, []))
            merged_env = dict(container_cfg.get("env", {}))
            merged_env.update(container_overrides.get("env", {}))
            container_cfg["env"] = merged_env

        binds = list(container_cfg.get("binds", []))
        binds = list(dict.fromkeys([str(item) for item in binds if item]))
        extra_args = list(container_cfg.get("extra_args", []))
        env_vars = dict(container_cfg.get("env", {}))

        sbatch_lines = [f"#SBATCH --job-name={job_name}"]
        for key in (
            "partition",
            "nodelist",
            "mem",
            "cpus-per-task",
            "time",
            "qos",
            "account",
            "gres",
            "constraint",
            "chdir",
        ):
            value = slurm_cfg.get(key)
            if value is not None and value != "":
                sbatch_lines.append(f"#SBATCH --{key}={value}")

        log_dir = script_path.resolve().parent
        out_prefix = log_dir / job_name
        sbatch_lines.append(f"#SBATCH --output={out_prefix}.out")
        sbatch_lines.append(f"#SBATCH --error={out_prefix}.err")

        bind_args = " ".join([f"--bind {shlex.quote(bind)}" for bind in binds])
        extra_arg_str = " ".join([str(arg) for arg in extra_args])
        env_arg_str = " ".join(
            [f"--env {shlex.quote(f'{key}={value}')}" for key, value in env_vars.items()]
        )
        cmd_str = shlex.join([str(item) for item in command])

        cache_lines = []
        if self.sif_cache:
            cache_lines.extend(
                [
                    f'export APPTAINER_CACHEDIR="{self.sif_cache}"',
                    'mkdir -p "$APPTAINER_CACHEDIR"',
                ]
            )

        script_lines = [
            "#!/bin/bash",
            *sbatch_lines,
            "",
            "set -euo pipefail",
            *cache_lines,
            "",
            "apptainer exec "
            f"{bind_args} {extra_arg_str} {env_arg_str} "
            f"{shlex.quote(str(image_uri))} {cmd_str}".strip(),
            "",
        ]
        script_content = "\n".join(script_lines)
        script_path.write_text(script_content)
        script_path.chmod(0o755)
        logger.debug(f"Created SLURM script: {script_path}")
        return script_content

    def _wait_for_slurm_job_completion(
        self,
        job_id: int,
        check_interval: int = 10,
    ) -> tuple[str, str, str, str, str, str, str, str]:
        """sacct로 단일 job의 최종 상태를 확인할 때까지 대기한다."""
        terminal_states = {
            "COMPLETED",
            "FAILED",
            "CANCELLED",
            "TIMEOUT",
            "OUT_OF_MEMORY",
            "NODE_FAIL",
            "PREEMPTED",
            "BOOT_FAIL",
            "DEADLINE",
        }

        while True:
            cmd = [
                "sacct",
                "--jobs",
                str(job_id),
                "--noheader",
                "--parsable2",
                "--format=JobIDRaw,JobName,State,ExitCode,Start,End,Elapsed,Submit,NodeList,AllocCPUS",
            ]
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode != 0:
                raise RuntimeError(f"sacct query failed for job {job_id}: {result.stderr}")

            for line in result.stdout.strip().split("\n"):
                if not line.strip():
                    continue
                (
                    job_id_raw,
                    job_name,
                    state,
                    exit_code,
                    start,
                    end,
                    elapsed,
                    submit,
                    node_list,
                    alloc_cpus,
                ) = line.split("|")
                if state in terminal_states:
                    return state, exit_code, start, end, elapsed, submit, node_list, alloc_cpus

            time.sleep(check_interval)

    # all_processes.log에 붙일 때 최대 라인 수 (초과 시 앞뒤만 남기고 생략, 반복 출력 방지)
    _STEP_LOG_MAX_LINES = 10000

    def _flush_log_handlers_for_file(self, log_path: Path) -> None:
        """같은 log_path에 쓰는 루트 로거 FileHandler를 flush하여, step 블록이 로그 라인 뒤에 오도록 한다."""
        try:
            target = str(log_path.resolve())
            root = logging.getLogger()
            for h in root.handlers:
                if isinstance(h, logging.FileHandler) and getattr(h, "baseFilename", None):
                    if Path(h.baseFilename).resolve() == Path(target):
                        h.flush()
                        break
        except Exception:
            pass

    def _append_step_logs_to_all_processes_log(
        self,
        script_path: Path,
        sample_name: str,
        step_name: str,
    ) -> None:
        out_path = script_path.with_suffix(".out")
        err_path = script_path.with_suffix(".err")

        def _read_truncated(path: Path, max_lines: int) -> str:
            if not path.exists():
                return "(no file)\n"
            text = path.read_text(errors="replace")
            lines = text.splitlines()
            if len(lines) <= max_lines:
                return text if text.endswith("\n") else text + "\n"
            head = max_lines // 2
            tail = max_lines - head
            return "\n".join(lines[:head] + [f"... truncated (total {len(lines)} lines) ..."] + lines[-tail:]) + "\n"

        # step 블록 쓰기 전에 같은 파일을 쓰는 로거를 flush → 출력 순서 보장
        self._flush_log_handlers_for_file(self.log_file)

        with self.log_file.open("a") as handle:
            handle.write(f"\n===== [STEP:{step_name}] SLURM OUT =====\n")
            handle.write(_read_truncated(out_path, self._STEP_LOG_MAX_LINES))
            handle.write(f"\n===== [STEP:{step_name}] SLURM ERR =====\n")
            handle.write(_read_truncated(err_path, self._STEP_LOG_MAX_LINES))
            handle.write("\n")

    def _submit_slurm_job(
        self,
        script_path: Path,
        sample_name: str,
        step_name: str,
    ) -> subprocess.CompletedProcess:
        """SLURM 작업 제출 및 완료 대기 후 done 파일을 생성한다. dry_run이면 제출 없이 스크립트만 두고 반환한다."""
        if self.dry_run:
            logger.info("Dry run: script only (no sbatch) — %s", script_path)
            return subprocess.CompletedProcess(
                args=["sbatch", str(script_path)],
                returncode=0,
                stdout="[dry run] not submitted",
                stderr="",
            )
        cmd = ["sbatch", str(script_path)]
        result = subprocess.run(cmd, capture_output=True, text=True)
        match = re.search(r"Submitted batch job (\d+)", result.stdout)
        if not match:
            logger.info(f"Failed to submit SLURM job: {script_path}")
            raise RuntimeError(f"Could not parse job id from sbatch output: {result.stdout}")
        job_id = int(match.group(1))
        logger.info(f"Submitting step: {step_name}, job ID: {job_id}")

        state, exit_code, start, end, elapsed, submit, node_list, alloc_cpus = self._wait_for_slurm_job_completion(job_id)
        logger.info(f"Completed step: {step_name}, job ID: {job_id}, start: {start}, end: {end}, elapsed: {elapsed}")
        self._append_step_logs_to_all_processes_log(script_path, sample_name, step_name)
        if state != "COMPLETED" or exit_code != "0:0":
            raise RuntimeError(f"SLURM job failed: job_id={job_id}, state={state}, exit_code={exit_code}")

        script_path.with_suffix(".done").write_text("done\n")
        return result

    # 스텝 단위 SLURM 옵션으로 사용할 수 있는 키 (step 최상위 또는 step.slurm)
    _STEP_SLURM_KEYS = (
        "partition",
        "nodelist",
        "mem",
        "cpus-per-task",
        "time",
        "qos",
        "account",
        "gres",
        "constraint",
        "chdir",
    )

    def _create_native_slurm_script(
        self,
        job_name: str,
        script_path: Path,
        command: Sequence[str],
        slurm_overrides: Optional[Dict[str, Any]] = None,
    ) -> str:
        """컨테이너 없이 노드에서 직접 실행하는 SLURM 스크립트를 생성한다 (image: none용)."""
        if self.scheduler != "slurm":
            raise ValueError(f"Unsupported scheduler: {self.scheduler}")
        if not command:
            raise ValueError("command must not be empty")

        slurm_cfg = dict(self.slurm_defaults or {})
        if slurm_overrides:
            slurm_cfg.update(slurm_overrides)

        sbatch_lines = [f"#SBATCH --job-name={job_name}"]
        for key in self._STEP_SLURM_KEYS:
            value = slurm_cfg.get(key)
            if value is not None and value != "":
                sbatch_lines.append(f"#SBATCH --{key}={value}")

        log_dir = script_path.resolve().parent
        out_prefix = log_dir / job_name
        sbatch_lines.append(f"#SBATCH --output={out_prefix}.out")
        sbatch_lines.append(f"#SBATCH --error={out_prefix}.err")

        cmd_str = shlex.join([str(item) for item in command])
        script_lines = [
            "#!/bin/bash",
            *sbatch_lines,
            "",
            "set -euo pipefail",
            "",
            cmd_str,
            "",
        ]
        script_content = "\n".join(script_lines)
        script_path.write_text(script_content)
        script_path.chmod(0o755)
        logger.debug(f"Created native SLURM script (no container): {script_path}")
        return script_content

    def run_pipeline(self, sample_name: str, process: str, force: bool = False) -> None:
        """config의 process 정의를 DAG로 해석해 step들을 비동기 실행한다."""
        logger.info(f"Sample: {sample_name} | Process Started: {process}")
        self.log_file = (
            self.run_dir
            / "90.artifacts"
            / sample_name
            / f"{self.execution_timestamp}_{sample_name}_all_processes.log"
        )

        process_cfg = [x for x in self.config["processes"] if x["name"] == process]
        if not process_cfg:
            raise ValueError(f"Unknown process: {process}")
        steps = process_cfg[0]["steps"]

        process_sample_dir = self.run_dir / process / sample_name
        process_sample_dir.mkdir(parents=True, exist_ok=True)

        asyncio.run(
            self._run_process_dag_async(
                sample_name=sample_name,
                process_name=process,
                steps=steps,
                process_sample_dir=process_sample_dir,
                force=force,
            )
        )

    def _build_step_command(self, step: dict, sample_name: str) -> list[str]:
        """step command 템플릿을 sample/thread 값으로 치환한다."""
        threads = (
            step.get("threads")
            or step.get("slurm", {}).get("cpus-per-task")
            or self.slurm_defaults.get("cpus-per-task")
            or 1
        )
        return [
            str(item)
            .replace("{sample_id}", sample_name)
            .replace("{threads}", str(threads))
            .replace("{thread}", str(threads))
            .replace("{run_dir}", str(self.run_dir))
            .replace("{run_id}", str(self.run_dir.name))
            for item in step["command"]
        ]

    def _resolve_dependency(self, dep: str, current_process: str) -> tuple[str, str]:
        """depends_on 문자열에서 (process, step)을 반환한다."""
        if "/" in dep:
            dep_process, dep_step = dep.split("/", 1)
            return dep_process, dep_step
        dep_process = self.step_to_process.get(dep)
        if dep_process:
            return dep_process, dep
        return current_process, dep

    def _done_file_path(self, process_name: str, sample_name: str, step_name: str) -> Path:
        """step 완료 파일 경로를 반환한다."""
        return self.run_dir / process_name / sample_name / f"{step_name}_{sample_name}.done"

    def _wait_for_done_file(self, done_file: Path, check_interval: int = 10) -> None:
        """done 파일이 생길 때까지 대기한다."""
        while not done_file.exists():
            time.sleep(check_interval)

    def _run_step_blocking(
        self,
        sample_name: str,
        step: dict,
        process_sample_dir: Path,
    ) -> None:
        """단일 step의 스크립트 생성/제출을 동기 방식으로 수행한다."""
        step_name = step["name"]
        image = step.get("image")
        command = self._build_step_command(step, sample_name)

        # 스텝 단위 SLURM 옵션: step 최상위(partition, nodelist 등) + step.slurm (step.slurm이 우선)
        slurm_overrides = {
            k: step[k] for k in self._STEP_SLURM_KEYS if step.get(k) is not None and step.get(k) != ""
        }
        if step.get("slurm"):
            slurm_overrides.update(step["slurm"])
        slurm_overrides = slurm_overrides or None

        container_overrides = step.get("container") or None
        job_name = f"{step_name}_{sample_name}"
        script_file = process_sample_dir / f"{job_name}.sh"

        if image is None or (isinstance(image, str) and image.strip().lower() == "none"):
            self._create_native_slurm_script(
                job_name=job_name,
                script_path=script_file,
                command=command,
                slurm_overrides=slurm_overrides,
            )
        else:
            self._create_apptainer_slurm_script(
                job_name=job_name,
                script_path=script_file,
                image=image,
                command=command,
                slurm_overrides=slurm_overrides,
                container_overrides=container_overrides,
            )
        self._submit_slurm_job(script_file, sample_name=sample_name, step_name=step_name)

    async def _run_process_dag_async(
        self,
        sample_name: str,
        process_name: str,
        steps: list[dict],
        process_sample_dir: Path,
        force: bool,
    ) -> None:
        """단일 process의 step DAG를 비동기 실행한다."""
        step_map = {step["name"]: step for step in steps}
        step_events = {step_name: asyncio.Event() for step_name in step_map}
        fail_event = asyncio.Event()
        failures: list[tuple[str, str]] = []

        async def run_step(step: dict) -> None:
            step_name = step["name"]
            done_file = self._done_file_path(process_name, sample_name, step_name)

            # 이미 완료된 step은 즉시 통과
            if done_file.exists() and not force:
                logger.info(f"Step {step_name} already completed: {done_file}")
                step_events[step_name].set()
                return

            # step에 tags가 있으면(값이 none/비어있지 않으면) CSV tag가 해당하는 샘플만 수행
            step_tags = step.get("tags")
            if step_tags is not None and step_tags != "none" and step_tags != []:
                tags_list = step_tags if isinstance(step_tags, list) else [step_tags]
                sample_tag = self.config.get("_sample_tags", {}).get(sample_name)
                if sample_tag not in tags_list:
                    logger.info(
                        "Skip step %s for sample %s (tag %r not in %s)",
                        step_name, sample_name, sample_tag, tags_list,
                    )
                    step_events[step_name].set()
                    return

            # 의존성 대기 (내부 step은 event, 외부 step은 done 파일)
            for dep in step.get("depends_on", []):
                dep_process, dep_step = self._resolve_dependency(dep, process_name)
                if dep_process == process_name and dep_step in step_events:
                    await step_events[dep_step].wait()
                else:
                    if dep_process in self.batch_processes:
                        # 의존 step이 batch → run_id 기준 done 하나만 대기
                        dep_sample = self.run_dir.name
                        dep_done = self._done_file_path(dep_process, dep_sample, dep_step)
                        logger.info(f"Waiting for dependency file: {dep_done}")
                        await asyncio.to_thread(self._wait_for_done_file, dep_done)
                    elif process_name in self.batch_processes:
                        # 현재 process는 batch, 의존 step은 샘플별 → 모든 샘플 done 대기
                        samples = self.config.get("_samples") or [self.run_dir.name]
                        for dep_sample in samples:
                            dep_done = self._done_file_path(dep_process, dep_sample, dep_step)
                            logger.info(f"Waiting for dependency file: {dep_done}")
                            await asyncio.to_thread(self._wait_for_done_file, dep_done)
                    else:
                        dep_done = self._done_file_path(dep_process, sample_name, dep_step)
                        logger.info(f"Waiting for dependency file: {dep_done}")
                        await asyncio.to_thread(self._wait_for_done_file, dep_done)

                if fail_event.is_set():
                    step_events[step_name].set()
                    return

            if fail_event.is_set():
                step_events[step_name].set()
                return

            try:
                await asyncio.to_thread(
                    self._run_step_blocking,
                    sample_name,
                    step,
                    process_sample_dir,
                )
            except Exception as exc:
                failures.append((step_name, str(exc)))
                fail_event.set()
                raise
            finally:
                # downstream 대기를 해제하기 위해 성공/실패 모두 event set
                step_events[step_name].set()

        tasks = [asyncio.create_task(run_step(step), name=step["name"]) for step in steps]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        if failures:
            step_name, message = failures[0]
            raise RuntimeError(f"Step {step_name} failed: {message}")

        for result in results:
            if isinstance(result, Exception):
                raise result
