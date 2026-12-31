"""The feature modules, in one place.

Every module has the same entry points, so a module can grow without touching this file:
``routes.router``, ``jobs.register`` and ``models`` (imported here to fill the shared metadata).
The catalogue, filament and inbox modules bring together facts from other modules. A module
whose changes can be undone from the history also has ``undoing.register`` (``core/undo.py``).
"""

from fastapi import APIRouter

from filamentry.activity import jobs as activity_jobs
from filamentry.activity import models as activity_models
from filamentry.activity import routes as activity_routes
from filamentry.ai import jobs as ai_jobs
from filamentry.ai import models as ai_models
from filamentry.ai import new_proposals as ai_new_proposals
from filamentry.ai import routes as ai_routes
from filamentry.ai import trial_pictures as ai_trial_pictures
from filamentry.ai import undoing as ai_undoing
from filamentry.alerts import jobs as alerts_jobs
from filamentry.alerts import models as alerts_models
from filamentry.alerts import routes as alerts_routes
from filamentry.alerts import service as alerts_service
from filamentry.alerts import undoing as alerts_undoing
from filamentry.auth import jobs as auth_jobs
from filamentry.auth import models as auth_models
from filamentry.auth import routes as auth_routes
from filamentry.catalogue import model_page as catalogue_model_page
from filamentry.catalogue import routes as catalogue_routes
from filamentry.catalogue import undoing as catalogue_undoing
from filamentry.core import plan_port
from filamentry.core.jobs import JobRegistry
from filamentry.core.listeners import subscribe
from filamentry.core.undo import UndoRegistry
from filamentry.demo import jobs as demo_jobs
from filamentry.demo import models as demo_models
from filamentry.demo import routes as demo_routes
from filamentry.filament import routes as filament_routes
from filamentry.filament import routes_apply as filament_apply
from filamentry.filament import undoing as filament_undoing
from filamentry.filament.slot_review import reviews as slot_reviews
from filamentry.filament.slot_review import routes as filament_slot_review
from filamentry.filament.slot_review import undoing as slot_review_undoing
from filamentry.imports import figure_catch_up as imports_figures
from filamentry.imports import figure_files as imports_figure_files
from filamentry.imports import jobs as imports_jobs
from filamentry.imports import models as imports_models
from filamentry.imports import routes as imports_routes
from filamentry.imports import undoing as imports_undoing
from filamentry.imports.drops import routes as imports_drops
from filamentry.imports.figure_store import FiguresChanged
from filamentry.inbox import routes as inbox_routes
from filamentry.library import jobs as library_jobs
from filamentry.library import models as library_models
from filamentry.library import routes as library_routes
from filamentry.library import undoing as library_undoing
from filamentry.library.deletion import ModelDeleted
from filamentry.library.in_use import RevisionInUse
from filamentry.library.part_edits import PartsEdited
from filamentry.library.shape_files import ShapeFilesAsked
from filamentry.library.units import UnitsChanged
from filamentry.planner import jobs as planner_jobs
from filamentry.planner import listening as planner_listening
from filamentry.planner import models as planner_models
from filamentry.planner import plan_models as planner_plan_models
from filamentry.planner import plan_undoing as planner_plan_undoing
from filamentry.planner import port as planner_port
from filamentry.planner import preferences as planner_preferences
from filamentry.planner import routes as planner_routes
from filamentry.planner import routes_accept as planner_routes_accept
from filamentry.planner import routes_builds as planner_routes_builds
from filamentry.planner import routes_calculate as planner_routes_calculate
from filamentry.planner import routes_estimate_reality as planner_routes_estimate_reality
from filamentry.planner import routes_follow as planner_routes_follow
from filamentry.planner import routes_forecast as planner_forecast
from filamentry.planner import routes_record as planner_record
from filamentry.planner import stopping as planner_stopping
from filamentry.planner import undoing as planner_undoing
from filamentry.planner.queue import routes as planner_queue
from filamentry.printer import jobs as printer_jobs
from filamentry.printer import models as printer_models
from filamentry.printer import routes as printer_routes
from filamentry.printer import undoing as printer_undoing
from filamentry.printer.filament_use import PrintChanged
from filamentry.printer.result_contracts import ReviewsAsked
from filamentry.spools import jobs as spools_jobs
from filamentry.spools import models as spools_models
from filamentry.spools import routes as spools_routes
from filamentry.spools.preferences import SpareAsked
from filamentry.spools.run_outcomes import GivenUpAsked
from filamentry.spools.stock import StockChanged
from filamentry.storage import jobs as storage_jobs
from filamentry.storage import models as storage_models
from filamentry.storage import routes as storage_routes

# The library announces which revision is in use; it may not call ``imports`` (core/listeners.py).
subscribe(RevisionInUse, imports_figures.revision_in_use)

# The same for the unit that the owner gives to the numbers of an STL.
subscribe(UnitsChanged, imports_figure_files.units_changed)

# The library asks which file holds the shape of a revision; it may not call ``imports`` either.
subscribe(ShapeFilesAsked, catalogue_model_page.answer_shape_files)

# The spools ask whether a planned print was given up; they may not call the planner.
subscribe(GivenUpAsked, planner_stopping.answer_given_up)

# The same for the spare filament that the owner wants.
subscribe(SpareAsked, planner_preferences.answer_spare)

# Only a mark that the plan has to be followed again: a job does that once the change is saved.
subscribe(PrintChanged, planner_listening.follow_later)
subscribe(ReviewsAsked, slot_reviews.answer_reviews)
subscribe(StockChanged, planner_listening.follow_later)
subscribe(RevisionInUse, planner_listening.follow_later)
subscribe(FiguresChanged, planner_listening.follow_later)

# Open projects go on with another revision in use, and with the edits of their parts. A job of the
# planner does that, because whoever announces them holds locks that go after those of a project.
subscribe(RevisionInUse, planner_listening.follow_revision)
subscribe(PartsEdited, planner_listening.follow_parts)

# ``printer`` and ``imports`` ask what a change means for the plan; they may not call ``planner``.
plan_port.connect(planner_port.PlannerPort())

# Alerts show how many of their pictures are in the owner's trial; they may not call ``ai``.
alerts_service.count_trial_copies_with(ai_trial_pictures.count_copies)

# Suggestions about a model that was deleted for good go with it.
subscribe(ModelDeleted, ai_new_proposals.model_deleted)

# The auth routes decide per route whether a session is needed; all others always need one.
PUBLIC_ROUTERS: list[APIRouter] = [auth_routes.router]

PROTECTED_ROUTERS: list[APIRouter] = [
    activity_routes.router,
    library_routes.router,
    catalogue_routes.router,
    imports_routes.router,
    imports_drops.router,
    spools_routes.router,
    filament_routes.router,
    filament_apply.router,
    filament_slot_review.router,
    planner_routes.router,
    planner_record.router,
    planner_forecast.router,
    planner_queue.router,
    planner_routes_calculate.router,
    planner_routes_accept.router,
    planner_routes_builds.router,
    planner_routes_estimate_reality.router,
    planner_routes_follow.router,
    printer_routes.router,
    alerts_routes.router,
    inbox_routes.router,
    ai_routes.router,
    demo_routes.router,
    storage_routes.router,
]

MODEL_MODULES = [
    activity_models,
    ai_models,
    alerts_models,
    auth_models,
    demo_models,
    imports_models,
    library_models,
    planner_models,
    planner_plan_models,
    printer_models,
    spools_models,
    storage_models,
]

_JOB_MODULES = [
    activity_jobs,
    ai_jobs,
    alerts_jobs,
    auth_jobs,
    demo_jobs,
    imports_jobs,
    library_jobs,
    planner_jobs,
    printer_jobs,
    spools_jobs,
    storage_jobs,
]

_UNDO_MODULES = [
    ai_undoing,
    alerts_undoing,
    # For the library and the spools: only these two can do the whole undo.
    catalogue_undoing,
    filament_undoing,
    slot_review_undoing,
    imports_undoing,
    # Only what the history asks about the things of the library, not the undo itself.
    library_undoing,
    planner_plan_undoing,
    planner_undoing,
    printer_undoing,
]


def build_job_registry() -> JobRegistry:
    registry = JobRegistry()

    for module in _JOB_MODULES:
        module.register(registry)

    return registry


def build_undo_registry() -> UndoRegistry:
    registry = UndoRegistry()

    for module in _UNDO_MODULES:
        module.register(registry)

    return registry
