# Requisition workspace

The discussion belongs to one requisition. Its current readers can read the latest 100 comments. Only human draft editors can post. Comments do not alter an approval or revise the financial record. Keep each original item ID as a historical reference, including when that item is removed. No comment body goes into a notification or an exported form.

GET and POST /api/labs/requisitions/{id}/comments use the normal data envelope. POST takes a nonblank body of at most 2,000 characters, a client_id UUID, an optional item_id and up to ten user IDs in mentions. Mentioning a person never grants access. The requisition lock serializes posts with role and line changes. A repeated client_id from the same author on the same request returns the original comment or a conflict if the content differs.

Apply the additive labs migration after confirming the database matches the parent PR. Review the generated API schema before release. Check that a viewer cannot write, a removed member cannot read, retries create only one notification, and a line from another request is rejected. Check the printed approval state after editing an approved draft. Existing procurement approval policy stays in force.
