Create an AI Connection of kind *Google* and set:

- **Model**: the model to use, for example `gemini-2.5-pro`.
- **API key**: an API key of Google AI Studio.
- **URL**: only needed to go through a proxy or gateway; leave it empty to call
  the Gemini API.
- **Temperature**: the connection defaults to 0.8. For Gemini 3 models, Google
  recommends setting it to 1.0.
- **Maximum Tokens**: the maximum length of each answer, thinking included.
- **Thinking Level**: how much a Gemini 3 or newer model thinks before
  answering. Leave it empty to use the default of the model.
