from django.utils.cache import add_never_cache_headers


class PrivatePanelHeaders:
    """No indexing or shared caching even on redirects and denied panel requests."""
    PATHS = ("/school-manager/", "/work-inbox/", "/substitutions/", "/parents/")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path_info.startswith(self.PATHS) or getattr(request, "school_account", None) is not None:
            response["X-Robots-Tag"] = "noindex, nofollow"
            add_never_cache_headers(response)
        return response
