Gemini API bodies in the documented REST shape (generativelanguage v1beta), written by
hand from the API reference rather than captured from live calls: no test may reach the
API, and there was no key when these were made. Replace them with real captures when a
key exists (`python -m app.scripts.smoke_extraction`, task 32), keeping the file names.
