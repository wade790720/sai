/**
 * How much room the conversation is taking (UI-HCI-001).
 *
 * Presentation state only — changing it never touches the thread, the
 * transcript, or the model's bounded session. There is no IDLE member: "idle"
 * is simply having no messages, which the stage derives.
 */
export type ConversationMode = 'compact' | 'expanded' | 'full'
