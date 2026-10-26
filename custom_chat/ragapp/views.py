from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView
from django.http import StreamingHttpResponse

from .models import Document
from .serializers import (
    AskQuestionSerializer,
    DocumentSerializer,
    DocumentUploadSerializer,
)
from .services import answer_question, index_document,delete_document_chunks, answer_question_stream



class UploadPDFView(APIView):
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        serializer = DocumentUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        document = serializer.save(
            status="uploaded",
            chunk_count=0,
            error_message="",
        )

        return Response(
            {
                "message": "PDF uploaded successfully. Document is not indexed yet.",
                "document": DocumentSerializer(document).data,
            },
            status=status.HTTP_201_CREATED,
        )


class IndexDocumentView(APIView):
    def post(self, request, document_id):
        document = get_object_or_404(Document, id=document_id)

        client_id = request.data.get("client_id")
        if client_id and document.client_id != client_id:
            return Response(
                {"message": "Document not found for this client."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if document.status == "processing":
            return Response(
                {
                    "message": "Document is already being processed.",
                    "document": DocumentSerializer(document).data,
                },
                status=status.HTTP_200_OK,
            )

        try:
            index_document(document)
        except Exception as exc:
            document.refresh_from_db()
            return Response(
                {
                    "message": "Indexing failed",
                    "error": str(exc),
                    "document": DocumentSerializer(document).data,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        document.refresh_from_db()
        return Response(
            {
                "message": "Document indexed successfully",
                "document": DocumentSerializer(document).data,
            },
            status=status.HTTP_200_OK,
        )


class AskQuestionView(APIView):
    def post(self, request):
        serializer = AskQuestionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        client_id = serializer.validated_data["client_id"]
        question = serializer.validated_data["question"]

        try:
            result = answer_question(client_id=client_id, question=question)
            return Response(result, status=status.HTTP_200_OK)
        except Exception as exc:
            return Response(
                {
                    "message": "Question answering failed",
                    "error": str(exc),
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class DocumentListView(APIView):
    def get(self, request):
        client_id = request.query_params.get("client_id")
        queryset = Document.objects.all().order_by("-created_at")

        if client_id:
            queryset = queryset.filter(client_id=client_id)

        data = DocumentSerializer(queryset, many=True).data
        return Response(data)


class DeleteDocumentView(APIView):
    def delete(self, request, document_id):
        document = get_object_or_404(Document, id=document_id)

        client_id = request.data.get("client_id") or request.query_params.get("client_id")
        if client_id and str(document.client_id) != str(client_id):
            return Response(
                {"message": "Document not found for this client."},
                status=status.HTTP_404_NOT_FOUND,
            )

        try:
            # delete vectors from Chroma first
            delete_document_chunks(document.id)

            # delete file from storage
            if document.file:
                document.file.delete(save=False)

            # delete DB row
            document.delete()

            return Response(
                {"message": "Document and related vector data deleted successfully."},
                status=status.HTTP_200_OK,
            )

        except Exception as exc:
            return Response(
                {
                    "message": "Failed to delete document and vector data.",
                    "error": str(exc),
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        



class AskQuestionStreamView(APIView):
    def post(self, request):
        serializer = AskQuestionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        client_id = serializer.validated_data["client_id"]
        question = serializer.validated_data["question"]

        def event_stream():
            try:
                for chunk in answer_question_stream(client_id=client_id, question=question):
                    yield f"data: {chunk}\n\n"
                yield "data: [DONE]\n\n"
            except Exception as exc:
                yield f"data: [ERROR] {str(exc)}\n\n"

        response = StreamingHttpResponse(
            event_stream(),
            content_type="text/event-stream",
        )
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        return response
