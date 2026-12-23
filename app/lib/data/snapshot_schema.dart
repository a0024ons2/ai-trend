// Generated from schemas/snapshot-v1.schema.json (schema v1).
const snapshotSchemaJson = r'''
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$defs": {
    "source": {
      "type": "object",
      "properties": {
        "url": {
          "type": "string",
          "minLength": 9,
          "maxLength": 1500,
          "pattern": "^https://"
        },
        "kind": {
          "enum": [
            "news",
            "comparison",
            "model",
            "benchmark"
          ]
        },
        "category": {
          "anyOf": [
            {
              "enum": [
                "gpt",
                "claude",
                "gemini",
                "copilot",
                "llm_oss"
              ]
            },
            {
              "type": "null"
            }
          ]
        },
        "status": {
          "enum": [
            "ok",
            "partial",
            "failed"
          ]
        },
        "checked_at": {
          "type": "string",
          "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$"
        },
        "last_success_at": {
          "anyOf": [
            {
              "type": "string",
              "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$"
            },
            {
              "type": "null"
            }
          ]
        },
        "document_hash": {
          "anyOf": [
            {
              "type": "string",
              "pattern": "^[a-f0-9]{64}$"
            },
            {
              "type": "null"
            }
          ]
        }
      },
      "required": [
        "url",
        "kind",
        "category",
        "status",
        "checked_at",
        "last_success_at",
        "document_hash"
      ],
      "additionalProperties": false
    },
    "fact": {
      "type": "object",
      "properties": {
        "value": {
          "type": [
            "string",
            "number",
            "boolean",
            "null"
          ],
          "maxLength": 500
        },
        "status": {
          "enum": [
            "verified",
            "unknown",
            "needs_review",
            "stale",
            "not_applicable"
          ]
        },
        "source_ids": {
          "type": "array",
          "items": {
            "type": "string",
            "pattern": "^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$"
          },
          "maxItems": 20
        },
        "checked_at": {
          "anyOf": [
            {
              "type": "string",
              "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$"
            },
            {
              "type": "null"
            }
          ]
        },
        "conditions": {
          "anyOf": [
            {
              "type": "string",
              "minLength": 1,
              "maxLength": 400
            },
            {
              "type": "null"
            }
          ]
        }
      },
      "required": [
        "value",
        "status",
        "source_ids",
        "checked_at",
        "conditions"
      ],
      "additionalProperties": false
    },
    "article": {
      "type": "object",
      "properties": {
        "id": {
          "type": "string",
          "pattern": "^a_[a-f0-9]{24}$"
        },
        "category": {
          "enum": [
            "gpt",
            "claude",
            "gemini",
            "copilot",
            "llm_oss"
          ]
        },
        "title_ja": {
          "type": "string",
          "minLength": 1,
          "maxLength": 150
        },
        "summary_ja": {
          "type": "string",
          "minLength": 1,
          "maxLength": 240
        },
        "published_at": {
          "type": "string",
          "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$"
        },
        "date_precision": {
          "enum": [
            "timestamp"
          ]
        },
        "importance": {
          "enum": [
            "high",
            "medium"
          ]
        },
        "source_ids": {
          "type": "array",
          "items": {
            "type": "string",
            "pattern": "^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$"
          },
          "maxItems": 10
        },
        "url": {
          "type": "string",
          "minLength": 9,
          "maxLength": 1500,
          "pattern": "^https://"
        },
        "summary_origin": {
          "enum": [
            "ai",
            "manual"
          ]
        }
      },
      "required": [
        "id",
        "category",
        "title_ja",
        "summary_ja",
        "published_at",
        "date_precision",
        "importance",
        "source_ids",
        "url",
        "summary_origin"
      ],
      "additionalProperties": false
    },
    "plan": {
      "type": "object",
      "properties": {
        "plan_id": {
          "type": "string",
          "pattern": "^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$"
        },
        "region": {
          "anyOf": [
            {
              "type": "string",
              "minLength": 1,
              "maxLength": 100
            },
            {
              "type": "null"
            }
          ]
        },
        "currency": {
          "anyOf": [
            {
              "type": "string",
              "pattern": "^[A-Z]{3}$"
            },
            {
              "type": "null"
            }
          ]
        },
        "tax": {
          "enum": [
            "included",
            "excluded",
            "unknown",
            "not_applicable"
          ]
        },
        "billing_cycle": {
          "enum": [
            "monthly",
            "yearly",
            "usage",
            "free",
            "unknown"
          ]
        },
        "amount": {
          "$ref": "#/$defs/fact"
        },
        "conditions": {
          "anyOf": [
            {
              "type": "string",
              "minLength": 1,
              "maxLength": 400
            },
            {
              "type": "null"
            }
          ]
        }
      },
      "required": [
        "plan_id",
        "region",
        "currency",
        "tax",
        "billing_cycle",
        "amount",
        "conditions"
      ],
      "additionalProperties": false
    },
    "benchmark": {
      "type": "object",
      "properties": {
        "model": {
          "type": "string",
          "minLength": 1,
          "maxLength": 120
        },
        "version": {
          "anyOf": [
            {
              "type": "string",
              "minLength": 1,
              "maxLength": 100
            },
            {
              "type": "null"
            }
          ]
        },
        "task": {
          "type": "string",
          "minLength": 1,
          "maxLength": 120
        },
        "metric": {
          "type": "string",
          "minLength": 1,
          "maxLength": 100
        },
        "value": {
          "$ref": "#/$defs/fact"
        },
        "unit": {
          "type": "string",
          "minLength": 1,
          "maxLength": 80
        },
        "dataset": {
          "type": "string",
          "minLength": 1,
          "maxLength": 100
        },
        "evaluation_conditions": {
          "anyOf": [
            {
              "type": "string",
              "minLength": 1,
              "maxLength": 400
            },
            {
              "type": "null"
            }
          ]
        },
        "measurement_date": {
          "anyOf": [
            {
              "type": "string",
              "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
            },
            {
              "type": "null"
            }
          ]
        },
        "publication_date": {
          "anyOf": [
            {
              "type": "string",
              "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
            },
            {
              "type": "null"
            }
          ]
        },
        "data_license": {
          "anyOf": [
            {
              "type": "string",
              "minLength": 1,
              "maxLength": 80
            },
            {
              "type": "null"
            }
          ]
        },
        "attribution": {
          "anyOf": [
            {
              "type": "string",
              "minLength": 1,
              "maxLength": 200
            },
            {
              "type": "null"
            }
          ]
        }
      },
      "required": [
        "model",
        "version",
        "task",
        "metric",
        "value",
        "unit",
        "dataset",
        "evaluation_conditions",
        "measurement_date",
        "publication_date",
        "data_license",
        "attribution"
      ],
      "additionalProperties": false
    },
    "comparison": {
      "type": "object",
      "properties": {
        "service_id": {
          "enum": [
            "chatgpt",
            "claude",
            "gemini",
            "microsoft_copilot",
            "github_copilot"
          ]
        },
        "name": {
          "type": "string",
          "minLength": 1,
          "maxLength": 100
        },
        "plans": {
          "type": "array",
          "items": {
            "$ref": "#/$defs/plan"
          },
          "maxItems": 30
        },
        "facts": {
          "type": "object",
          "properties": {
            "CMP-01": {
              "$ref": "#/$defs/fact"
            },
            "CMP-02": {
              "$ref": "#/$defs/fact"
            },
            "CMP-03": {
              "$ref": "#/$defs/fact"
            },
            "CMP-04": {
              "$ref": "#/$defs/fact"
            },
            "CMP-05": {
              "$ref": "#/$defs/fact"
            },
            "CMP-06": {
              "$ref": "#/$defs/fact"
            },
            "CMP-07": {
              "$ref": "#/$defs/fact"
            },
            "CMP-08": {
              "$ref": "#/$defs/fact"
            },
            "CMP-09": {
              "$ref": "#/$defs/fact"
            },
            "CMP-10": {
              "$ref": "#/$defs/fact"
            },
            "CMP-11": {
              "$ref": "#/$defs/fact"
            }
          },
          "required": [
            "CMP-01",
            "CMP-02",
            "CMP-03",
            "CMP-04",
            "CMP-05",
            "CMP-06",
            "CMP-07",
            "CMP-08",
            "CMP-09",
            "CMP-10",
            "CMP-11"
          ],
          "additionalProperties": false
        },
        "benchmarks": {
          "type": "array",
          "items": {
            "$ref": "#/$defs/benchmark"
          },
          "maxItems": 100
        }
      },
      "required": [
        "service_id",
        "name",
        "plans",
        "facts",
        "benchmarks"
      ],
      "additionalProperties": false
    },
    "llm": {
      "type": "object",
      "properties": {
        "model_id": {
          "type": "string",
          "pattern": "^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$"
        },
        "family": {
          "type": "string",
          "minLength": 1,
          "maxLength": 100
        },
        "version": {
          "anyOf": [
            {
              "type": "string",
              "minLength": 1,
              "maxLength": 100
            },
            {
              "type": "null"
            }
          ]
        },
        "release_date": {
          "anyOf": [
            {
              "type": "string",
              "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
            },
            {
              "type": "null"
            }
          ]
        },
        "facts": {
          "type": "object",
          "properties": {
            "OSS-01": {
              "$ref": "#/$defs/fact"
            },
            "OSS-02": {
              "$ref": "#/$defs/fact"
            },
            "OSS-03": {
              "$ref": "#/$defs/fact"
            },
            "OSS-04": {
              "$ref": "#/$defs/fact"
            },
            "OSS-05": {
              "$ref": "#/$defs/fact"
            },
            "OSS-06": {
              "$ref": "#/$defs/fact"
            },
            "OSS-07": {
              "$ref": "#/$defs/fact"
            },
            "OSS-08": {
              "$ref": "#/$defs/fact"
            }
          },
          "required": [
            "OSS-01",
            "OSS-02",
            "OSS-03",
            "OSS-04",
            "OSS-05",
            "OSS-06",
            "OSS-07",
            "OSS-08"
          ],
          "additionalProperties": false
        },
        "license_id": {
          "$ref": "#/$defs/fact"
        },
        "license_url": {
          "anyOf": [
            {
              "type": "string",
              "minLength": 9,
              "maxLength": 1500,
              "pattern": "^https://"
            },
            {
              "type": "null"
            }
          ]
        },
        "local_execution": {
          "$ref": "#/$defs/fact"
        },
        "api": {
          "$ref": "#/$defs/fact"
        },
        "benchmarks": {
          "type": "array",
          "items": {
            "$ref": "#/$defs/benchmark"
          },
          "maxItems": 100
        }
      },
      "required": [
        "model_id",
        "family",
        "version",
        "release_date",
        "facts",
        "license_id",
        "license_url",
        "local_execution",
        "api",
        "benchmarks"
      ],
      "additionalProperties": false
    },
    "widget": {
      "type": "object",
      "properties": {
        "article_id": {
          "anyOf": [
            {
              "type": "string",
              "pattern": "^a_[a-f0-9]{24}$"
            },
            {
              "type": "null"
            }
          ]
        },
        "status": {
          "enum": [
            "ok",
            "no_update",
            "partial",
            "unconfirmed"
          ]
        }
      },
      "required": [
        "article_id",
        "status"
      ],
      "additionalProperties": false
    }
  },
  "type": "object",
  "properties": {
    "schema_version": {
      "const": 1
    },
    "generated_at": {
      "type": "string",
      "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$"
    },
    "window_end": {
      "type": "string",
      "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$"
    },
    "status": {
      "enum": [
        "ok",
        "partial",
        "failed"
      ]
    },
    "sources": {
      "type": "object",
      "additionalProperties": {
        "$ref": "#/$defs/source"
      },
      "maxProperties": 200
    },
    "articles": {
      "type": "object",
      "additionalProperties": {
        "$ref": "#/$defs/article"
      },
      "maxProperties": 200
    },
    "daily_ids": {
      "type": "array",
      "items": {
        "type": "string",
        "pattern": "^a_[a-f0-9]{24}$"
      },
      "maxItems": 10
    },
    "weekly_ids": {
      "type": "array",
      "items": {
        "type": "string",
        "pattern": "^a_[a-f0-9]{24}$"
      },
      "maxItems": 5
    },
    "widget": {
      "type": "object",
      "properties": {
        "gpt": {
          "$ref": "#/$defs/widget"
        },
        "claude": {
          "$ref": "#/$defs/widget"
        },
        "gemini": {
          "$ref": "#/$defs/widget"
        },
        "copilot": {
          "$ref": "#/$defs/widget"
        },
        "llm_oss": {
          "$ref": "#/$defs/widget"
        }
      },
      "required": [
        "gpt",
        "claude",
        "gemini",
        "copilot",
        "llm_oss"
      ],
      "additionalProperties": false
    },
    "comparison": {
      "type": "array",
      "items": {
        "$ref": "#/$defs/comparison"
      },
      "maxItems": 5
    },
    "llm_oss": {
      "type": "array",
      "items": {
        "$ref": "#/$defs/llm"
      },
      "maxItems": 100
    }
  },
  "required": [
    "schema_version",
    "generated_at",
    "window_end",
    "status",
    "sources",
    "articles",
    "daily_ids",
    "weekly_ids",
    "widget",
    "comparison",
    "llm_oss"
  ],
  "additionalProperties": false
}
''';
