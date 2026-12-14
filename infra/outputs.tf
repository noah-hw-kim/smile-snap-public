output "function_url" {
  value = aws_lambda_function_url.api.function_url
}

output "generation_queue_url" {
  value = aws_sqs_queue.generation.url
}
