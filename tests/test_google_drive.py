import unittest

from connectors.google_drive import FOLDER_MIME_TYPE, GoogleDriveConnector


class FakeRequest:
    def __init__(self, result):
        self.result = result

    def execute(self, **kwargs):
        return self.result


class FakeFiles:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def list(self, **kwargs):
        self.calls.append(kwargs)
        folder_id = kwargs["q"].split("'", 2)[1]
        return FakeRequest(self.responses[(folder_id, kwargs.get("pageToken"))])


class FakeService:
    def __init__(self, responses):
        self.files_api = FakeFiles(responses)

    def files(self):
        return self.files_api


class GoogleDriveTests(unittest.TestCase):
    def test_pagination_recursion_and_mime_types(self):
        responses = {
            ("root", None): {
                "files": [
                    {"id": "folder", "name": "Policies", "mimeType": FOLDER_MIME_TYPE},
                    {"id": "txt", "name": "note.txt", "mimeType": "text/plain", "modifiedTime": "t"},
                ],
                "nextPageToken": "next",
            },
            ("root", "next"): {
                "files": [
                    {"id": "pdf", "name": "guide.pdf", "mimeType": "application/pdf", "modifiedTime": "t2"},
                    {"id": "docx", "name": "policy.docx", "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "modifiedTime": "t4"},
                ]
            },
            ("folder", None): {
                "files": [{"id": "doc", "name": "Native Doc", "mimeType": "application/vnd.google-apps.document", "modifiedTime": "t3"}]
            },
        }
        connector = GoogleDriveConnector.__new__(GoogleDriveConnector)
        connector.service = FakeService(responses)
        files = connector.list_files("root")
        self.assertEqual(len(files), 4)
        self.assertEqual({file["mimeType"] for file in files}, {
            "text/plain", "application/pdf", "application/vnd.google-apps.document",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        })
        self.assertIn("/Policies/Native Doc", {file["path"] for file in files})
        self.assertEqual(len(connector.service.files_api.calls), 3)
        self.assertTrue(all("trashed = false" in call["q"] for call in connector.service.files_api.calls))


if __name__ == "__main__":
    unittest.main()
