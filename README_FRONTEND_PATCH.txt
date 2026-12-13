EyeCare AI Assistant UI cleanup patch

Contents
- frontend/components/AIAssistantWidget.tsx

Changes
- Removes the Patient / Local RAG / Authorized patient context subtitle below the assistant title.
- Removes the assistant panel's Answer language English/Urdu toggle. The existing app-wide language setting still controls answer language.
- Removes the RAG badge beside Listen.
- Displays only explicitly mapped frontend Expo screen sources, using friendly screen names.
- Hides backend file references, patient-record pseudo-sources, and unknown/unmapped sources. The Sources section is omitted when no known frontend screen source exists.
- Keeps the existing assistant API contract, chat sessions, voice input, Listen action, and authorized patient context behavior.

Installation
1. Back up the existing frontend/components/AIAssistantWidget.tsx.
2. Extract this ZIP into the project root (for example, F:\Fyp retinopathy) and allow it to replace only frontend/components/AIAssistantWidget.tsx.
3. Do not replace backend files or any other frontend files.
4. Restart the Expo frontend with its normal project command (for example, npx expo start --clear).

No backend files are included in this patch.
