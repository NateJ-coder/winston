// Made by make_sample.py. Everything here is invented.
const SAMPLE_DAYS = {
 "quiet": {
  "brief": {
   "date": "2026-12-07",
   "first": [
    {
     "id": "t1",
     "text": "Send the signed lease to the new tenant",
     "status": "open",
     "status_at": "2026-12-06T06:00:00+00:00",
     "due_at": "2026-12-08",
     "asked_at": "2026-12-06T06:00:00+00:00",
     "asked_by": "Priya Naidoo",
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 30,
     "level": "normal",
     "why": [
      {
       "points": 30,
       "reason": "due tomorrow"
      }
     ]
    },
    {
     "id": "t2",
     "text": "Choose a paint colour for the entrance hall",
     "status": "open",
     "status_at": "2026-12-06T06:00:00+00:00",
     "due_at": "2026-12-23",
     "asked_at": "2026-12-06T06:00:00+00:00",
     "asked_by": "Trustees",
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 0,
     "level": "low",
     "why": []
    },
    {
     "id": "t3",
     "text": "Choose new chairs for the clubhouse",
     "status": "open",
     "status_at": "2026-12-06T06:00:00+00:00",
     "due_at": "2027-01-16",
     "asked_at": "2026-12-06T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 0,
     "level": "low",
     "why": []
    }
   ],
   "more": [],
   "to_confirm": [],
   "closures_to_check": [],
   "sources_behind": [],
   "sources_missing": []
  },
  "events": [
   {
    "day": 0,
    "at": "14:00",
    "text": "Coffee with Maya",
    "where": "The Greenhouse"
   },
   {
    "day": 1,
    "at": "09:30",
    "text": "Site visit",
    "where": "Block B"
   }
  ],
  "mail": [
   {
    "who": "Priya Naidoo",
    "about": "The lease",
    "gist": "She's ready to move in and needs the signed copy.",
    "answer": true
   },
   {
    "who": "Garden centre",
    "about": "Summer plants",
    "gist": "Their December catalogue.",
    "answer": false
   }
  ],
  "done": [
   "Booked the window cleaner"
  ],
  "suggestion": "It's a quiet day. Shall I find the lease so it's ready to send?"
 },
 "busy": {
  "brief": {
   "date": "2026-12-07",
   "first": [
    {
     "id": "t5",
     "text": "Pay the security company's invoice",
     "status": "open",
     "status_at": "2026-11-28T06:00:00+00:00",
     "due_at": "2026-12-05",
     "asked_at": "2026-11-28T06:00:00+00:00",
     "asked_by": "Accounts",
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 71,
     "level": "urgent",
     "why": [
      {
       "points": 47,
       "reason": "overdue by 2 days"
      },
      {
       "points": 15,
       "reason": "money involved ('invoice')"
      },
      {
       "points": 9,
       "reason": "waiting 9 days"
      }
     ]
    },
    {
     "id": "t1",
     "text": "Reply to the attorney about the boundary wall",
     "status": "open",
     "status_at": "2026-12-03T06:00:00+00:00",
     "due_at": "2026-12-08",
     "asked_at": "2026-12-03T06:00:00+00:00",
     "asked_by": "Dana Mokoena",
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 69,
     "level": "urgent",
     "why": [
      {
       "points": 30,
       "reason": "due tomorrow"
      },
      {
       "points": 35,
       "reason": "legal risk ('attorney')"
      },
      {
       "points": 4,
       "reason": "waiting 4 days"
      }
     ]
    },
    {
     "id": "t2",
     "text": "Approve the plumber's quote for unit 7",
     "status": "open",
     "status_at": "2026-12-05T06:00:00+00:00",
     "due_at": "2026-12-07",
     "asked_at": "2026-12-05T06:00:00+00:00",
     "asked_by": "Sam Botha",
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 60,
     "level": "urgent",
     "why": [
      {
       "points": 45,
       "reason": "due today"
      },
      {
       "points": 15,
       "reason": "money involved ('quote')"
      }
     ]
    }
   ],
   "more": [
    {
     "id": "t3",
     "text": "Send the owners their annual statements",
     "status": "open",
     "status_at": "2026-12-01T06:00:00+00:00",
     "due_at": "2026-12-07",
     "asked_at": "2026-12-01T06:00:00+00:00",
     "asked_by": "Alex Lin",
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 51,
     "level": "high",
     "why": [
      {
       "points": 45,
       "reason": "due today"
      },
      {
       "points": 6,
       "reason": "waiting 6 days"
      }
     ]
    },
    {
     "id": "t4",
     "text": "Sign the insurance renewal",
     "status": "open",
     "status_at": "2026-12-04T06:00:00+00:00",
     "due_at": "2026-12-07",
     "asked_at": "2026-12-04T06:00:00+00:00",
     "asked_by": "Broker",
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 48,
     "level": "high",
     "why": [
      {
       "points": 45,
       "reason": "due today"
      },
      {
       "points": 3,
       "reason": "waiting 3 days"
      }
     ]
    },
    {
     "id": "t8",
     "text": "Check the levy increase letter before it goes out",
     "status": "open",
     "status_at": "2026-12-06T06:00:00+00:00",
     "due_at": "2026-12-09",
     "asked_at": "2026-12-06T06:00:00+00:00",
     "asked_by": "Accounts",
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 45,
     "level": "high",
     "why": [
      {
       "points": 30,
       "reason": "due in 2 days"
      },
      {
       "points": 15,
       "reason": "money involved ('levy')"
      }
     ]
    },
    {
     "id": "t7",
     "text": "Answer unit 12 about the parking bay",
     "status": "open",
     "status_at": "2026-12-02T06:00:00+00:00",
     "due_at": "2026-12-09",
     "asked_at": "2026-12-02T06:00:00+00:00",
     "asked_by": "Unit 12",
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 35,
     "level": "high",
     "why": [
      {
       "points": 30,
       "reason": "due in 2 days"
      },
      {
       "points": 5,
       "reason": "waiting 5 days"
      }
     ]
    },
    {
     "id": "t6",
     "text": "Confirm the date for the annual meeting",
     "status": "open",
     "status_at": "2026-12-05T06:00:00+00:00",
     "due_at": "2026-12-09",
     "asked_at": "2026-12-05T06:00:00+00:00",
     "asked_by": "Trustees",
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 30,
     "level": "normal",
     "why": [
      {
       "points": 30,
       "reason": "due in 2 days"
      }
     ]
    },
    {
     "id": "t9",
     "text": "Get a second quote for the gate motor",
     "status": "open",
     "status_at": "2026-12-05T06:00:00+00:00",
     "due_at": "2026-12-10",
     "asked_at": "2026-12-05T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 30,
     "level": "normal",
     "why": [
      {
       "points": 15,
       "reason": "due in 3 days"
      },
      {
       "points": 15,
       "reason": "money involved ('quote')"
      }
     ]
    },
    {
     "id": "t16",
     "text": "Book the lift inspection",
     "status": "open",
     "status_at": "2026-12-03T06:00:00+00:00",
     "due_at": "2026-12-14",
     "asked_at": "2026-12-03T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 19,
     "level": "normal",
     "why": [
      {
       "points": 15,
       "reason": "due in 7 days"
      },
      {
       "points": 4,
       "reason": "waiting 4 days"
      }
     ]
    },
    {
     "id": "t11",
     "text": "Review the cleaning contract",
     "status": "open",
     "status_at": "2026-12-04T06:00:00+00:00",
     "due_at": "2026-12-12",
     "asked_at": "2026-12-04T06:00:00+00:00",
     "asked_by": "Trustees",
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 18,
     "level": "normal",
     "why": [
      {
       "points": 15,
       "reason": "due in 5 days"
      },
      {
       "points": 3,
       "reason": "waiting 3 days"
      }
     ]
    },
    {
     "id": "t10",
     "text": "Send the gardener next month's schedule",
     "status": "open",
     "status_at": "2026-12-06T06:00:00+00:00",
     "due_at": "2026-12-11",
     "asked_at": "2026-12-06T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 15,
     "level": "normal",
     "why": [
      {
       "points": 15,
       "reason": "due in 4 days"
      }
     ]
    },
    {
     "id": "t12",
     "text": "Update the contact list for block B",
     "status": "open",
     "status_at": "2026-12-05T06:00:00+00:00",
     "due_at": "2026-12-12",
     "asked_at": "2026-12-05T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 15,
     "level": "normal",
     "why": [
      {
       "points": 15,
       "reason": "due in 5 days"
      }
     ]
    },
    {
     "id": "t14",
     "text": "Write the December newsletter",
     "status": "open",
     "status_at": "2026-12-05T06:00:00+00:00",
     "due_at": "2026-12-13",
     "asked_at": "2026-12-05T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 15,
     "level": "normal",
     "why": [
      {
       "points": 15,
       "reason": "due in 6 days"
      }
     ]
    },
    {
     "id": "t13",
     "text": "Send photos of the damaged paving",
     "status": "open",
     "status_at": "2026-12-06T06:00:00+00:00",
     "due_at": "2026-12-13",
     "asked_at": "2026-12-06T06:00:00+00:00",
     "asked_by": "Insurer",
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 15,
     "level": "normal",
     "why": [
      {
       "points": 15,
       "reason": "due in 6 days"
      }
     ]
    },
    {
     "id": "t15",
     "text": "Arrange keys for the new tenant in unit 3",
     "status": "open",
     "status_at": "2026-12-06T06:00:00+00:00",
     "due_at": "2026-12-14",
     "asked_at": "2026-12-06T06:00:00+00:00",
     "asked_by": "Priya Naidoo",
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 15,
     "level": "normal",
     "why": [
      {
       "points": 15,
       "reason": "due in 7 days"
      }
     ]
    },
    {
     "id": "t30",
     "text": "Water meter readings for November",
     "status": "waiting",
     "status_at": "2026-12-07T06:00:00+00:00",
     "due_at": "2026-12-09",
     "asked_at": "2026-12-03T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": "the meter company",
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 14,
     "level": "low",
     "why": [
      {
       "points": 30,
       "reason": "due in 2 days"
      },
      {
       "points": 4,
       "reason": "waiting 4 days"
      },
      {
       "points": -20,
       "reason": "waiting on the meter company"
      }
     ]
    },
    {
     "id": "t33",
     "text": "Corrected electricity account",
     "status": "waiting",
     "status_at": "2026-12-07T06:00:00+00:00",
     "due_at": "2026-12-12",
     "asked_at": "2026-11-27T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": "the council",
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 5,
     "level": "low",
     "why": [
      {
       "points": 15,
       "reason": "due in 5 days"
      },
      {
       "points": 10,
       "reason": "waiting 10 days"
      },
      {
       "points": -20,
       "reason": "waiting on the council"
      }
     ]
    },
    {
     "id": "t19",
     "text": "Replace the notice board",
     "status": "open",
     "status_at": "2026-12-02T06:00:00+00:00",
     "due_at": "2026-12-21",
     "asked_at": "2026-12-02T06:00:00+00:00",
     "asked_by": "Trustees",
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 5,
     "level": "low",
     "why": [
      {
       "points": 5,
       "reason": "waiting 5 days"
      }
     ]
    },
    {
     "id": "t29",
     "text": "Geyser claim for unit 4",
     "status": "waiting",
     "status_at": "2026-12-07T06:00:00+00:00",
     "due_at": "2026-12-10",
     "asked_at": "2026-11-29T06:00:00+00:00",
     "asked_by": "Unit 4",
     "waiting_on": "the insurer",
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 3,
     "level": "low",
     "why": [
      {
       "points": 15,
       "reason": "due in 3 days"
      },
      {
       "points": 8,
       "reason": "waiting 8 days"
      },
      {
       "points": -20,
       "reason": "waiting on the insurer"
      }
     ]
    },
    {
     "id": "t31",
     "text": "Roof repair report",
     "status": "waiting",
     "status_at": "2026-12-07T06:00:00+00:00",
     "due_at": "2026-12-13",
     "asked_at": "2026-11-30T06:00:00+00:00",
     "asked_by": "Trustees",
     "waiting_on": "the contractor",
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 2,
     "level": "low",
     "why": [
      {
       "points": 15,
       "reason": "due in 6 days"
      },
      {
       "points": 7,
       "reason": "waiting 7 days"
      },
      {
       "points": -20,
       "reason": "waiting on the contractor"
      }
     ]
    },
    {
     "id": "t17",
     "text": "Check the pool chemicals order",
     "status": "open",
     "status_at": "2026-12-06T06:00:00+00:00",
     "due_at": "2026-12-16",
     "asked_at": "2026-12-06T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 0,
     "level": "low",
     "why": []
    },
    {
     "id": "t18",
     "text": "Plan the January site visits",
     "status": "open",
     "status_at": "2026-12-05T06:00:00+00:00",
     "due_at": "2026-12-19",
     "asked_at": "2026-12-05T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 0,
     "level": "low",
     "why": []
    },
    {
     "id": "t20",
     "text": "Ask about solar panels for the clubhouse",
     "status": "open",
     "status_at": "2026-12-05T06:00:00+00:00",
     "due_at": "2026-12-25",
     "asked_at": "2026-12-05T06:00:00+00:00",
     "asked_by": "Unit 9",
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 0,
     "level": "low",
     "why": []
    },
    {
     "id": "t21",
     "text": "Compare internet providers for the office",
     "status": "open",
     "status_at": "2026-12-06T06:00:00+00:00",
     "due_at": "2026-12-27",
     "asked_at": "2026-12-06T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 0,
     "level": "low",
     "why": []
    },
    {
     "id": "t22",
     "text": "Order new visitor parking signs",
     "status": "open",
     "status_at": "2026-12-06T06:00:00+00:00",
     "due_at": "2026-12-28",
     "asked_at": "2026-12-06T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 0,
     "level": "low",
     "why": []
    },
    {
     "id": "t23",
     "text": "Archive last year's minutes",
     "status": "open",
     "status_at": "2026-12-05T06:00:00+00:00",
     "due_at": null,
     "asked_at": "2026-12-05T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 0,
     "level": "low",
     "why": []
    },
    {
     "id": "t25",
     "text": "Find the old building plans",
     "status": "open",
     "status_at": "2026-12-05T06:00:00+00:00",
     "due_at": null,
     "asked_at": "2026-12-05T06:00:00+00:00",
     "asked_by": "Architect",
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 0,
     "level": "low",
     "why": []
    },
    {
     "id": "t27",
     "text": "Collect feedback on the new intercom",
     "status": "open",
     "status_at": "2026-12-05T06:00:00+00:00",
     "due_at": null,
     "asked_at": "2026-12-05T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 0,
     "level": "low",
     "why": []
    },
    {
     "id": "t24",
     "text": "Tidy the shared contacts",
     "status": "open",
     "status_at": "2026-12-06T06:00:00+00:00",
     "due_at": null,
     "asked_at": "2026-12-06T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 0,
     "level": "low",
     "why": []
    },
    {
     "id": "t26",
     "text": "Choose a supplier for LED lights",
     "status": "open",
     "status_at": "2026-12-06T06:00:00+00:00",
     "due_at": null,
     "asked_at": "2026-12-06T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 0,
     "level": "low",
     "why": []
    },
    {
     "id": "t28",
     "text": "Label the spare keys",
     "status": "open",
     "status_at": "2026-12-06T06:00:00+00:00",
     "due_at": null,
     "asked_at": "2026-12-06T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": null,
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": 0,
     "level": "low",
     "why": []
    },
    {
     "id": "t32",
     "text": "New gate remote for unit 15",
     "status": "waiting",
     "status_at": "2026-12-07T06:00:00+00:00",
     "due_at": null,
     "asked_at": "2026-12-04T06:00:00+00:00",
     "asked_by": "Unit 15",
     "waiting_on": "the supplier",
     "source": "Invented",
     "pinned": false,
     "kind": "task",
     "points": -17,
     "level": "low",
     "why": [
      {
       "points": 3,
       "reason": "waiting 3 days"
      },
      {
       "points": -20,
       "reason": "waiting on the supplier"
      }
     ]
    }
   ],
   "to_confirm": [
    {
     "id": "u3",
     "text": "Update the emergency numbers",
     "status": "to_confirm",
     "status_at": "2026-11-07T06:00:00+00:00",
     "due_at": null,
     "asked_at": "2026-11-07T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": null,
     "source": "Old email",
     "pinned": false,
     "kind": "task",
     "points": 115,
     "level": "urgent",
     "why": [
      {
       "points": 100,
       "reason": "safety or essential service ('emergency')"
      },
      {
       "points": 15,
       "reason": "waiting 30 days"
      }
     ]
    },
    {
     "id": "u2",
     "text": "Call back about the fence",
     "status": "to_confirm",
     "status_at": "2026-11-17T06:00:00+00:00",
     "due_at": null,
     "asked_at": "2026-11-17T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": null,
     "source": "Old email",
     "pinned": false,
     "kind": "task",
     "points": 15,
     "level": "normal",
     "why": [
      {
       "points": 15,
       "reason": "waiting 20 days"
      }
     ]
    },
    {
     "id": "u1",
     "text": "Send Helena the old parking plan",
     "status": "to_confirm",
     "status_at": "2026-11-25T06:00:00+00:00",
     "due_at": null,
     "asked_at": "2026-11-25T06:00:00+00:00",
     "asked_by": null,
     "waiting_on": null,
     "source": "Old email",
     "pinned": false,
     "kind": "task",
     "points": 12,
     "level": "low",
     "why": [
      {
       "points": 12,
       "reason": "waiting 12 days"
      }
     ]
    }
   ],
   "closures_to_check": [],
   "sources_behind": [],
   "sources_missing": []
  },
  "events": [
   {
    "day": 0,
    "at": "10:00",
    "text": "Site visit with the plumber",
    "where": "Unit 7"
   },
   {
    "day": 0,
    "at": "11:30",
    "text": "Call with the insurer",
    "where": "Phone"
   },
   {
    "day": 0,
    "at": "14:00",
    "text": "Trustees' meeting",
    "where": "Clubhouse"
   },
   {
    "day": 0,
    "at": "16:00",
    "text": "Interview a new cleaner",
    "where": "Office"
   },
   {
    "day": 1,
    "at": "09:00",
    "text": "Accounts review",
    "where": "Office"
   },
   {
    "day": 1,
    "at": "13:00",
    "text": "Lift inspection",
    "where": "Block A"
   }
  ],
  "mail": [
   {
    "who": "Dana Mokoena",
    "about": "Boundary wall",
    "gist": "The attorney needs your answer by tomorrow.",
    "answer": true
   },
   {
    "who": "Sam Botha",
    "about": "Quote for unit 7",
    "gist": "The plumber can start today if you approve.",
    "answer": true
   },
   {
    "who": "Alex Lin",
    "about": "Annual statements",
    "gist": "Asks when the owners will get them.",
    "answer": true
   },
   {
    "who": "Unit 12",
    "about": "Parking bay",
    "gist": "Someone keeps parking in their bay.",
    "answer": true
   },
   {
    "who": "Broker",
    "about": "Insurance renewal",
    "gist": "Needs your signature today.",
    "answer": true
   },
   {
    "who": "Helena Moore",
    "about": "Paving photos",
    "gist": "Sent three more photos.",
    "answer": false
   },
   {
    "who": "Council",
    "about": "Planned maintenance",
    "gist": "Water off for two hours next Tuesday.",
    "answer": false
   },
   {
    "who": "Gate company",
    "about": "Service report",
    "gist": "Everything passed.",
    "answer": false
   },
   {
    "who": "Trustees",
    "about": "Meeting agenda",
    "gist": "The final version.",
    "answer": false
   },
   {
    "who": "Pool service",
    "about": "Monthly visit",
    "gist": "Done on Friday.",
    "answer": false
   },
   {
    "who": "Oliver Park",
    "about": "Friday supper",
    "gist": "Same place, same time.",
    "answer": false
   },
   {
    "who": "Office supplies",
    "about": "Your order",
    "gist": "Arriving on Wednesday.",
    "answer": false
   }
  ],
  "done": [
   "Sent the meeting agenda",
   "Booked the electrician",
   "Answered unit 2 about the noise",
   "Filed the November invoices"
  ],
  "suggestion": "Your call with the insurer is at 11:30. Shall I find the geyser claim for you?"
 },
 "urgent": {
  "id": "urgent",
  "text": "Burst pipe at unit 7",
  "status": "open",
  "status_at": "2026-12-07T06:00:00+00:00",
  "due_at": "2026-12-07",
  "asked_at": "2026-12-07T06:00:00+00:00",
  "asked_by": "Unit 7",
  "waiting_on": null,
  "source": "Invented",
  "pinned": false,
  "kind": "task",
  "points": 145,
  "level": "urgent",
  "why": [
   {
    "points": 45,
    "reason": "due today"
   },
   {
    "points": 100,
    "reason": "safety or essential service ('burst pipe')"
   }
  ]
 }
};
