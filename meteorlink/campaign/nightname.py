"""The name of the folder of a night: the date of its evening, local time of the site (YYYY-MM-DD)."""

import datetime as dt

from meteorlink.recording import layout
from meteorlink.core import utc_now


def default_day():
    """The evening of the night to propose, local time of the site (Machine > Disks and folders): before 08:00 it is
    the night that started the evening before, after that the coming one (layout.night_name, the same rule)."""
    from meteorlink.campaign.disks import site_zone   # disks.py imports this module
    local = utc_now().astimezone(site_zone()[0])
    return local - dt.timedelta(days=1) if local.hour < layout.NIGHT_STARTS_HOUR else local


def default_night():
    """The name of the folder of the night to propose: the date of its evening, YYYY-MM-DD."""
    return default_day().strftime("%Y-%m-%d")
