from django.db import models


class Document(models.Model):
    STATUS_CHOICES = [
        ("uploaded", "Uploaded"),
        ("processing", "Processing"),
        ("ready", "Ready"),
        ("failed", "Failed"),
    ]

    client_id = models.CharField(max_length=100, db_index=True)
    title = models.CharField(max_length=255)
    file = models.FileField(upload_to="pdfs/")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="uploaded")
    chunk_count = models.PositiveIntegerField(default=0)
    error_message = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.client_id} - {self.title}"
