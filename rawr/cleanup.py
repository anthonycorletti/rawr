from dataclasses import dataclass, field

import modal

from rawr import runs


@dataclass
class CleanupPlan:
    environment: str
    app_id: str | None = None
    sandboxes: dict[str, str] = field(default_factory=dict)
    volumes: dict[str, str] = field(default_factory=dict)


def discover(environment: str, *, volumes: bool) -> CleanupPlan:
    plan = CleanupPlan(environment)
    records = runs.recent()
    if volumes:
        outputs = {run.volume for run in records if run.job and not run.output_deleted}
        for volume in modal.Volume.objects.list(environment_name=environment):
            if volume.name and volume.name in outputs:
                plan.volumes[volume.name] = volume.object_id

    try:
        app = modal.App.lookup(
            runs.APP_NAME, environment_name=environment, create_if_missing=False
        )
    except modal.exception.NotFoundError:
        return plan

    info = app.info()
    # Modal lists deployed workloads in name-to-ID maps. App.stop would stop them too.
    if any(value for value in vars(info).values() if isinstance(value, dict)):
        raise RuntimeError("Refusing to stop rawr. The app has other workloads.")
    plan.app_id = info.app_id
    labels = {run.sandbox: run.name for run in records if run.sandbox}
    for remote in modal.Sandbox.list(app_id=info.app_id):
        if remote.get_tags().get("managed-by") != runs.APP_NAME:
            raise RuntimeError(
                f"Refusing to stop rawr. Unrecognized sandbox {remote.object_id}."
            )
        plan.sandboxes[remote.object_id] = labels.get(remote.object_id, runs.APP_NAME)
    return plan


def apply(plan: CleanupPlan):
    if discover(plan.environment, volumes=bool(plan.volumes)) != plan:
        raise RuntimeError(
            "Modal resources changed during confirmation. Run cleanup again."
        )

    if plan.app_id:
        modal.App.lookup(plan.app_id).stop()
        print("Stopped the rawr app.")

    for run in runs.recent():
        if run.sandbox in plan.sandboxes:
            run.save(status="ended", phase=None)
        if not run.job or run.volume not in plan.volumes:
            continue
        modal.Volume.objects.delete(
            run.volume, environment_name=plan.environment, allow_missing=True
        )
        run.save(output_deleted=True)
        print(f"Deleted volume {run.volume}.")
