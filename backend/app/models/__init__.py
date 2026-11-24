"""Modèles SQLAlchemy. Importés ici pour qu'Alembic les découvre tous."""
from .alert import Alert, Threshold  # noqa: F401
from .device import Device, Sensor  # noqa: F401
from .forecast import ForecastPoint, ForecastRun  # noqa: F401
from .measure import Measure  # noqa: F401
from .notification import Notification  # noqa: F401
from .ratelimit import RateLimitHit  # noqa: F401
from .role import Permission, Role, role_permissions  # noqa: F401
from .setting import AppSetting  # noqa: F401
from .summary import HourlySummary, MeasureArchive, TaskRun  # noqa: F401
from .token import AuthToken  # noqa: F401
from .user import Identity, User  # noqa: F401
