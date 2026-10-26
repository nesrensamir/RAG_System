from django.urls import path
from .views import AskQuestionView, DocumentListView, IndexDocumentView, UploadPDFView, DeleteDocumentView,AskQuestionStreamView

urlpatterns = [
    path("upload-pdf/", UploadPDFView.as_view(), name="upload-pdf"),
    path("documents/<int:document_id>/index/", IndexDocumentView.as_view(), name="index-document"),
    path("ask/", AskQuestionView.as_view(), name="ask-question"),
    path("ask-stream/", AskQuestionStreamView.as_view(), name="ask-question-stream"),
    path("documents/", DocumentListView.as_view(), name="documents-list"),
        path("documents/<int:document_id>/delete/", DeleteDocumentView.as_view(), name="delete-document"),
]
