"""Select the enrollment used by existing CKA course and terminal entry points."""
from .content_registry import CKA_EDITION
from .models import Enrollment


def cka_edition_filter():
    return (Enrollment.vendor_id == "cncf", Enrollment.certification_id == "cka",
            Enrollment.exam_version == CKA_EDITION)
