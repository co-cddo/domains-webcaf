from django import template

register = template.Library()

# The name of the service, shown in the header of every page.
SERVICE_NAME = "Assess and manage your council's cyber resilience"


@register.simple_tag()
def service_name() -> str:
    """
    The service name for the header.

    A tag rather than a context processor, so it also works on pages rendered
    without a request, such as the 500 error page.
    """
    return SERVICE_NAME
