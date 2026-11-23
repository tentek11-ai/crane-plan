"""Protected boundary for data used by every PPRk release consumer."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

from .calculation_models import CatalogBundle
from .engine.integration import ScenarioVerificationV21
from .models import ProjectInput, ScenarioResult
from .project_io import load_project_calculation_package
from .recalculation import engineering_input_sha256
from .stage1_workflow import load_accepted_stage1_release_inputs


@dataclass(frozen=True)
class AcceptedReleaseInputs:
    project: ProjectInput
    scenario: ScenarioResult
    verification: ScenarioVerificationV21
    scenario_index: int
    variant_id: str
    engineering_sha256: str

    def _release_args(self) -> tuple[object, ...]:
        return (self.project, self.scenario, self.verification, self.scenario_index)

    def __iter__(self):
        return iter(self._release_args())

    def __getitem__(self, index):
        return self._release_args()[index]


def resolve_accepted_release_inputs(
    project_dir: Path,
    project: ProjectInput,
    catalog: CatalogBundle,
) -> AcceptedReleaseInputs:
    """Load the accepted Stage 1 package and prove it belongs to ``project``."""
    project_dir = Path(project_dir)
    package_path = project_dir / "calculation" / "accepted-package.json"
    if not package_path.is_file():
        raise ValueError("Не найден защищённый пакет принятого расчёта этапа 1")
    try:
        package = load_project_calculation_package(project_dir)
    except (OSError, TypeError, ValueError) as exc:
        raise ValueError(f"Повреждён защищённый пакет принятого расчёта этапа 1: {exc}") from exc

    accepted_sha256 = project.accepted_stage1_sha256.strip()
    package_sha256 = package.envelope.get("engineering_input_sha256", "").strip()
    current_sha256 = engineering_input_sha256(project)
    if not accepted_sha256:
        raise ValueError("В проекте отсутствует идентификатор принятого расчёта этапа 1")
    if package_sha256 != accepted_sha256:
        raise ValueError("Защищённый пакет не соответствует принятому расчёту проекта")
    if current_sha256 != accepted_sha256:
        raise ValueError("Инженерные данные изменились и не соответствуют принятому расчёту")

    try:
        scenario, verification = load_accepted_stage1_release_inputs(
            project_dir, project, catalog,
        )
    except (OSError, TypeError, ValueError) as exc:
        raise ValueError(f"Защищённый пакет принятого расчёта непригоден для выпуска: {exc}") from exc
    if not verification.release_allowed:
        raise ValueError("Принятый расчёт не разрешён для предварительного выпуска ППРк")
    return AcceptedReleaseInputs(
        project=deepcopy(project),
        scenario=scenario,
        verification=verification,
        scenario_index=0,
        variant_id=package.selected_id,
        engineering_sha256=accepted_sha256,
    )
