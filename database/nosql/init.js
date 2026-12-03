const admin = db.getSiblingDB("admin");
admin.auth(process.env.MONGO_INITDB_ROOT_USERNAME, process.env.MONGO_INITDB_ROOT_PASSWORD);
const tourism = db.getSiblingDB(process.env.MONGO_APP_DATABASE);

const uuid = {
  bsonType: "string",
  pattern: "^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
};
const nonnegativeInteger = { bsonType: ["int", "long"], minimum: 0 };

function ensureCollection(name, schema) {
  const options = {
    validator: { $jsonSchema: schema },
    validationLevel: "strict",
    validationAction: "error",
  };
  if (tourism.getCollectionInfos({ name }).length === 0) {
    tourism.createCollection(name, options);
  } else {
    const result = tourism.runCommand({ collMod: name, ...options });
    if (result.ok !== 1) throw new Error("Could not update validator for " + name);
  }
}

ensureCollection("reviews", {
  bsonType: "object",
  additionalProperties: false,
  required: ["user_id", "target_type", "target_id", "rating", "comment", "created_at", "updated_at"],
  properties: {
    _id: { bsonType: "objectId" },
    user_id: { anyOf: [uuid, { bsonType: "null" }] },
    target_type: { enum: ["poi", "destination"] },
    target_id: uuid,
    rating: { bsonType: ["int", "long"], minimum: 1, maximum: 5 },
    comment: { bsonType: "string" },
    language: { bsonType: "string" },
    created_at: { bsonType: "date" },
    updated_at: { bsonType: "date" },
  },
});

ensureCollection("activity_events", {
  bsonType: "object",
  additionalProperties: false,
  required: ["user_id", "event_type", "created_at", "details"],
  properties: {
    _id: { bsonType: "objectId" },
    user_id: uuid,
    event_type: { enum: ["poi_view", "semantic_search"] },
    poi_id: uuid,
    created_at: { bsonType: "date" },
    details: { bsonType: "object" },
  },
  oneOf: [
    {
      required: ["poi_id"],
      properties: {
        event_type: { enum: ["poi_view"] },
        details: {
          additionalProperties: false,
          properties: {
            source: { bsonType: "string" },
            view_duration_s: nonnegativeInteger,
          },
        },
      },
    },
    {
      not: { required: ["poi_id"] },
      properties: {
        event_type: { enum: ["semantic_search"] },
        details: {
          additionalProperties: false,
          required: ["query_text"],
          properties: {
            query_text: { bsonType: "string" },
            result_count: nonnegativeInteger,
          },
        },
      },
    },
  ],
});

tourism.reviews.createIndex(
  { target_type: 1, target_id: 1, created_at: -1, _id: -1 },
  { name: "reviews_by_target_recent" },
);
tourism.reviews.createIndex(
  { user_id: 1 },
  { name: "reviews_by_author_active", partialFilterExpression: { user_id: { $type: "string" } } },
);
tourism.activity_events.createIndex(
  { user_id: 1, event_type: 1, created_at: -1 },
  { name: "events_by_user_type_recent" },
);
tourism.activity_events.createIndex(
  { user_id: 1, created_at: -1, _id: -1 },
  { name: "events_by_user_history" },
);
tourism.activity_events.createIndex(
  { created_at: 1 },
  { name: "events_retention_12_months", expireAfterSeconds: 31536000 },
);
print("MongoDB validators and indexes are ready.");
