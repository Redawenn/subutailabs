import { z } from "zod";

const unknownRecordSchema = z.record(z.string(), z.unknown());

export const adminMeSchema = z.object({
  user_id: z.string(),
  email: z.string().nullable().optional(),
  display_name: z.string().nullable().optional(),
  is_active: z.boolean()
});

export const adminPlanKeySchema = z.enum(["free", "starter", "pro", "enterprise"]);

export const adminPlanAssignRequestSchema = z.object({
  target_user_id: z.string().uuid(),
  plan_key: adminPlanKeySchema,
  note: z.string().max(1000).optional()
});

export const adminPlanAssignResponseSchema = z.object({
  user_id: z.string(),
  plan_key: adminPlanKeySchema,
  source: z.string(),
  updated_at: z.string()
});

export const adminAuditLogOutcomeSchema = z.enum(["success", "denied", "failed"]);

export const adminAuditLogSchema = z.object({
  id: z.number(),
  occurred_at: z.string(),
  actor_user_id: z.string().nullable().optional(),
  endpoint: z.string(),
  http_method: z.string(),
  action: z.string(),
  outcome: adminAuditLogOutcomeSchema,
  target_user_id: z.string().nullable().optional(),
  details: unknownRecordSchema
});

export const adminAuditLogListSchema = z.object({
  rows: z.array(adminAuditLogSchema),
  total: z.number(),
  limit: z.number(),
  offset: z.number()
});

export type AdminMe = z.infer<typeof adminMeSchema>;
export type AdminPlanAssignRequest = z.infer<typeof adminPlanAssignRequestSchema>;
export type AdminPlanAssignResponse = z.infer<typeof adminPlanAssignResponseSchema>;
export type AdminAuditLog = z.infer<typeof adminAuditLogSchema>;
export type AdminAuditLogList = z.infer<typeof adminAuditLogListSchema>;
