# Async diary generation: the API enqueues {"jobId"}, the same Lambda consumes it.
resource "aws_sqs_queue" "generation_dlq" {
  name                      = "smile-snap-generation-dlq"
  message_retention_seconds = 1209600 # 14 days to inspect failed jobs
}

resource "aws_sqs_queue" "generation" {
  name                       = "smile-snap-generation"
  visibility_timeout_seconds = 360 # >= 6x the Lambda timeout (60 s), per AWS guidance

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.generation_dlq.arn
    maxReceiveCount     = 3 # must match MAX_RECEIVES in server/services/generation_services.py
  })
}

resource "aws_lambda_event_source_mapping" "generation" {
  event_source_arn = aws_sqs_queue.generation.arn
  function_name    = aws_lambda_function.api.arn
  batch_size       = 1 # a raised error retries exactly one job

  scaling_config {
    maximum_concurrency = 2 # caps worker runs so a burst can't starve the API (same function)
  }

  depends_on = [aws_iam_role_policy.lambda_sqs]
}

# API sends jobs; the event source mapping receives/deletes; the worker shortens visibility for retry backoff.
resource "aws_iam_role_policy" "lambda_sqs" {
  name = "smile-snap-sqs-generation"
  role = aws_iam_role.lambda_exec.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "sqs:SendMessage",
        "sqs:ReceiveMessage",
        "sqs:DeleteMessage",
        "sqs:GetQueueAttributes",
        "sqs:ChangeMessageVisibility",
      ]
      Resource = aws_sqs_queue.generation.arn
    }]
  })
}
