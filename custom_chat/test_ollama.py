import requests

# Define the server URL and model
server_url = "http://localhost:11434/api/generate"
model_name = "llama2"

# Define the prompt
prompt = "What is the capital of France?"

# Send the request to the Ollama server
response = requests.post(
    server_url,
    json={"model": model_name, "prompt": prompt}
)

# Print the response
if response.status_code == 200:
    print("Response:", response.json().get("response"))
else:
    print("Error:", response.status_code, response.text)
