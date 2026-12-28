from rest_framework.metadata import SimpleMetadata


class SnakeCaseMetadata(SimpleMetadata):
    def determine_metadata(self, request, view):
        data = super().determine_metadata(request, view)
        if "actions" in data:
            data["actions"] = {method.lower(): fields for method, fields in data["actions"].items()}
        return data
