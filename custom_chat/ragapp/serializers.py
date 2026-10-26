from rest_framework import serializers
from .models import Document


class DocumentUploadSerializer(serializers.ModelSerializer):
    class Meta:
        model = Document
        fields = [
            "id",
            "client_id",
            "title",
            "file",
            "status",
            "chunk_count",
            "error_message",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "status",
            "chunk_count",
            "error_message",
            "created_at",
        ]

    def validate_file(self, value):
        if not value.name.lower().endswith(".pdf"):
            raise serializers.ValidationError("Only PDF files are allowed.")
        return value


class AskQuestionSerializer(serializers.Serializer):
    client_id = serializers.CharField(max_length=100)
    question = serializers.CharField()


class DocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Document
        fields = [
            "id",
            "client_id",
            "title",
            "file",
            "status",
            "chunk_count",
            "error_message",
            "created_at",
        ]
