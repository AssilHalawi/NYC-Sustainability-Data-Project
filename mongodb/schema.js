// Run explicitly with mongosh; selects only the approved project database.
// No analytical indexes are created. _id's unique index is automatic.
(function () {
const requestSchema = {
  "bsonType": "object",
  "required": ["_id", "district_key", "request_kind", "agency", "problem", "dates", "geography", "address", "park", "road", "quality", "closure_duration_hours", "source"],
  "additionalProperties": false,
  "properties": {
    "_id": {"bsonType": "string", "minLength": 1},
    "district_key": {"enum": [null, "MANHATTAN-01", "MANHATTAN-02", "MANHATTAN-03", "MANHATTAN-04", "MANHATTAN-05", "MANHATTAN-06", "MANHATTAN-07", "MANHATTAN-08", "MANHATTAN-09", "MANHATTAN-10", "MANHATTAN-11", "MANHATTAN-12", "BRONX-01", "BRONX-02", "BRONX-03", "BRONX-04", "BRONX-05", "BRONX-06", "BRONX-07", "BRONX-08", "BRONX-09", "BRONX-10", "BRONX-11", "BRONX-12", "BROOKLYN-01", "BROOKLYN-02", "BROOKLYN-03", "BROOKLYN-04", "BROOKLYN-05", "BROOKLYN-06", "BROOKLYN-07", "BROOKLYN-08", "BROOKLYN-09", "BROOKLYN-10", "BROOKLYN-11", "BROOKLYN-12", "BROOKLYN-13", "BROOKLYN-14", "BROOKLYN-15", "BROOKLYN-16", "BROOKLYN-17", "BROOKLYN-18", "QUEENS-01", "QUEENS-02", "QUEENS-03", "QUEENS-04", "QUEENS-05", "QUEENS-06", "QUEENS-07", "QUEENS-08", "QUEENS-09", "QUEENS-10", "QUEENS-11", "QUEENS-12", "QUEENS-13", "QUEENS-14", "STATEN ISLAND-01", "STATEN ISLAND-02", "STATEN ISLAND-03"]},
    "request_kind": {"enum": ["adverse_complaint", "service_demand", "mixed_or_unspecified", "unclassified_review"]},
    "agency": {
      "bsonType": "object", "additionalProperties": false,
      "properties": {"code": {"bsonType": ["string", "null"]}, "name": {"bsonType": ["string", "null"]}}
    },
    "problem": {
      "bsonType": "object", "required": ["descriptors"], "additionalProperties": false,
      "properties": {
        "complaint_type": {"bsonType": ["string", "null"]},
        "descriptors": {
          "bsonType": "array", "maxItems": 2,
          "items": {
            "bsonType": "object", "required": ["level", "value"], "additionalProperties": false,
            "properties": {"level": {"bsonType": "int", "enum": [1, 2]}, "value": {"bsonType": ["string", "null"]}}
          }
        }
      }
    },
    "dates": {
      "bsonType": "object", "additionalProperties": false,
      "properties": {
        "created_local": {"bsonType": ["string", "null"]},
        "created_utc": {"bsonType": ["date", "null"]},
        "closed_local": {"bsonType": ["string", "null"]},
        "closed_utc": {"bsonType": ["date", "null"]},
        "resolution_updated_local": {"bsonType": ["string", "null"]},
        "resolution_updated_utc": {"bsonType": ["date", "null"]},
        "due_local": {"bsonType": ["string", "null"]},
        "due_utc": {"bsonType": ["date", "null"]}
      }
    },
    "status": {"bsonType": ["string", "null"]},
    "resolution_description": {"bsonType": ["string", "null"]},
    "closure_duration_hours": {"bsonType": ["double", "null"]},
    "open_data_channel_type": {"bsonType": ["string", "null"]},
    "geography": {
      "bsonType": "object", "additionalProperties": false,
      "properties": {
        "borough": {"bsonType": ["string", "null"]},
        "community_board": {"bsonType": ["string", "null"]},
        "council_district": {"bsonType": ["string", "null"]},
        "police_precinct": {"bsonType": ["string", "null"]},
        "bbl": {"bsonType": ["string", "null"]},
        "latitude": {"bsonType": ["double", "null"]},
        "longitude": {"bsonType": ["double", "null"]},
        "x_coordinate_state_plane": {"bsonType": ["double", "null"]},
        "y_coordinate_state_plane": {"bsonType": ["double", "null"]},
        "location_invalid_source": {},
        "location": {
          "bsonType": ["object", "null"], "required": ["type", "coordinates"], "additionalProperties": false,
          "properties": {
            "type": {"enum": ["Point"]},
            "coordinates": {
              "bsonType": "array", "minItems": 2, "maxItems": 2,
              "items": [
                {"bsonType": ["double", "int", "long"], "minimum": -180, "maximum": 180},
                {"bsonType": ["double", "int", "long"], "minimum": -90, "maximum": 90}
              ]
            }
          }
        }
      }
    },
    "address": {
      "bsonType": "object", "additionalProperties": false,
      "properties": {
        "location_type": {"bsonType": ["string", "null"]},
        "incident_zip": {"bsonType": ["string", "null"]},
        "incident_address": {"bsonType": ["string", "null"]},
        "street_name": {"bsonType": ["string", "null"]},
        "cross_street_1": {"bsonType": ["string", "null"]},
        "cross_street_2": {"bsonType": ["string", "null"]},
        "intersection_street_1": {"bsonType": ["string", "null"]},
        "intersection_street_2": {"bsonType": ["string", "null"]},
        "address_type": {"bsonType": ["string", "null"]},
        "city": {"bsonType": ["string", "null"]},
        "landmark": {"bsonType": ["string", "null"]},
        "facility_type": {"bsonType": ["string", "null"]}
      }
    },
    "park": {
      "bsonType": "object", "additionalProperties": false,
      "properties": {"park_facility_name": {"bsonType": ["string", "null"]}, "park_borough": {"bsonType": ["string", "null"]}}
    },
    "road": {
      "bsonType": "object", "additionalProperties": false,
      "properties": {
        "bridge_highway_name": {"bsonType": ["string", "null"]},
        "bridge_highway_direction": {"bsonType": ["string", "null"]},
        "road_ramp": {"bsonType": ["string", "null"]},
        "bridge_highway_segment": {"bsonType": ["string", "null"]}
      }
    },
    "quality": {
      "bsonType": "object", "additionalProperties": false,
      "required": ["input_invalid", "closed_before_created", "resolution_before_created", "status_date_conflict", "zip_format_invalid"],
      "properties": {
        "input_invalid": {"bsonType": "bool"},
        "closed_before_created": {"bsonType": "bool"},
        "resolution_before_created": {"bsonType": "bool"},
        "status_date_conflict": {"bsonType": "bool"},
        "zip_format_invalid": {"bsonType": "bool"}
      }
    },
    "source": {
      "bsonType": "object", "required": ["file", "line"], "additionalProperties": false,
      "properties": {"file": {"bsonType": "string", "minLength": 1}, "line": {"bsonType": "long", "minimum": 1}}
    }
  }
};

// Apply only after checking existing documents; never drop a collection or index.
const projectDb = db.getSiblingDB("nyc_waste_management");
const validator = { $jsonSchema: requestSchema };
let result;
if (projectDb.getCollectionNames().includes("service_requests")) {
  const invalid = projectDb.service_requests.countDocuments({ $nor: [validator] });
  if (invalid !== 0) {
    throw new Error("Existing documents fail the proposed schema; investigate before changing validation.");
  }
  result = projectDb.runCommand({
    collMod: "service_requests", validator: validator,
    validationLevel: "strict", validationAction: "error"
  });
} else {
  result = projectDb.createCollection("service_requests", {
    validator: validator, validationLevel: "strict", validationAction: "error"
  });
}
// Compass does not provide the assert helper. Thrown command errors propagate;
// returned failures must also stop before the success message.
if (!result || result.ok !== 1) {
  throw new Error("Schema command failed: " + (result && result.errmsg ? result.errmsg : "missing or unsuccessful command result"));
}
print("Schema applied to nyc_waste_management.service_requests; no analytical indexes created.");
})();
