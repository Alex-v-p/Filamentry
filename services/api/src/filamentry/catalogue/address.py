"""What the address of a library page says: the library's filters, and those about filament."""

from filamentry.core.pagination import Limit, Offset
from filamentry.library.saved_filters import SavedFilters

# D1, "Many models": this many at a time.
MODELS_AT_ONCE = 24


class CatalogueView(SavedFilters):
    """Every filter and order of the library.

    ASSUMPTION(free-filament-only): ``fits_on_hand`` "all" counts like "free". The choice
    "Everything on the spools" is left out until there are plans that reserve filament.
    """

    recent_only: bool = False
    archived_only: bool = False


class CataloguePage(CatalogueView):
    """The filters with the part of the list to show. One model, so each field is a parameter."""

    limit: Limit = MODELS_AT_ONCE
    offset: Offset = 0
