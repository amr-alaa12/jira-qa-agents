// Sample stories for the demo. `buggy` is the first code, which its tests catch; `code` is the healed one.
const shipping = {
  story: {
    key: "SHOP-12",
    title: "Shipping fee by parcel weight",
    description:
      "As a customer, I want to see the shipping fee for my parcel before I pay, so that the total does not surprise me.",
    acceptance_criteria: [
      "A parcel of up to 1 kg costs 30 EGP.",
      "Every started kilogram above the first adds 10 EGP.",
      "A weight of zero or less is refused.",
    ],
    priority: "High",
    story_points: 3,
    status: "In Progress",
  },
  skeleton: "def shipping_fee(weight_kg):",
  maxHeals: 2,
  files: {
    tests: `import pytest

from solution import shipping_fee


@pytest.mark.parametrize("weight", [0.2, 1])
def test_up_to_one_kilogram(weight):
    assert shipping_fee(weight) == 30


def test_a_started_kilogram_counts():
    assert shipping_fee(2.5) == 50


@pytest.mark.parametrize("weight", [0, -1])
def test_refuses_no_weight(weight):
    with pytest.raises(ValueError):
        shipping_fee(weight)
`,
    buggy: `def shipping_fee(weight_kg):
    """The fee in EGP for one parcel."""
    if weight_kg <= 0:
        raise ValueError("The weight must be more than zero.")
    extra = max(weight_kg - 1, 0)
    return 30 + 10 * int(extra)
`,
    code: `import math


def shipping_fee(weight_kg):
    """The fee in EGP for one parcel."""
    if weight_kg <= 0:
        raise ValueError("The weight must be more than zero.")
    extra = max(weight_kg - 1, 0)
    return 30 + 10 * math.ceil(extra)  # a started kilogram counts
`,
  },
  failure: {
    test_name: "test_a_started_kilogram_counts",
    message: "assert 40 == 50",
    traceback: "    assert shipping_fee(2.5) == 50\nE   assert 40 == 50\nE    +  where 40 = shipping_fee(2.5)",
  },
  plain: "A parcel of 2.5 kg should cost 50 EGP, but the code says 40.",
  cause: "The code rounds a started kilogram down. The second criterion counts every started kilogram.",
  cases: [
    ["Parcel of exactly 1 kg", "boundary", "weight_kg = 1", ["Call shipping_fee(1)"], "30"],
    ["Parcel with a started kilogram", "boundary", "weight_kg = 2.5", ["Call shipping_fee(2.5)"], "50"],
    ["Parcel without weight", "validation", "weight_kg = 0", ["Call shipping_fee(0)"], "The weight is refused"],
  ],
};

const discount = {
  story: {
    key: "SHOP-15",
    title: "Discount code at checkout",
    description: "As a customer, I want to enter a discount code, so that I pay the advertised price.",
    acceptance_criteria: [
      "The code WELCOME10 takes 10% off the total.",
      "Capital and small letters make no difference.",
      "An unknown code is refused and the total stays the same.",
    ],
    priority: "Medium",
    story_points: 5,
    status: "To Do",
  },
  skeleton: "def apply_discount(total, code):",
  maxHeals: 3,
  files: {
    tests: `import pytest

from solution import apply_discount


def test_takes_ten_percent_off():
    assert apply_discount(200, "WELCOME10") == 180


def test_ignores_letter_case():
    assert apply_discount(200, "welcome10") == 180


def test_refuses_an_unknown_code():
    with pytest.raises(ValueError):
        apply_discount(200, "FREE")
`,
    buggy: `DISCOUNTS = {"WELCOME10": 10}


def apply_discount(total, code):
    """The total after the discount."""
    if code not in DISCOUNTS:
        raise ValueError("This code does not exist.")
    return round(total * (100 - DISCOUNTS[code]) / 100, 2)
`,
    code: `DISCOUNTS = {"WELCOME10": 10}


def apply_discount(total, code):
    """The total after the discount."""
    percent = DISCOUNTS.get(code.strip().upper())
    if percent is None:
        raise ValueError("This code does not exist.")
    return round(total * (100 - percent) / 100, 2)
`,
  },
  failure: {
    test_name: "test_ignores_letter_case",
    message: "ValueError: This code does not exist.",
    traceback: '    apply_discount(200, "welcome10")\nE   ValueError: This code does not exist.',
  },
  plain: "The code welcome10 should work in small letters too, but it is refused.",
  cause: "The code compares the letters exactly. The second criterion says that their case makes no difference.",
  cases: [
    ["Known code", "calculation", 'total = 200, code = "WELCOME10"', ["Apply the code"], "180"],
    ["Code in small letters", "validation", 'code = "welcome10"', ["Apply the code"], "180"],
  ],
};

const password = {
  story: {
    key: "SHOP-18",
    title: "Password rules at sign-up",
    description: "As a new customer, I want to know if my password is strong enough, so that my account is safe.",
    acceptance_criteria: [
      "A password has at least 8 characters.",
      "It contains at least one letter and one digit.",
    ],
    priority: "Highest",
    story_points: 2,
    status: "In Review",
  },
  skeleton: "def is_strong(password):",
  maxHeals: 2,
  files: {
    tests: `import pytest

from solution import is_strong


def test_accepts_letters_and_digits():
    assert is_strong("cairo2026")


@pytest.mark.parametrize("password", ["abc1234", "", "onlyletters", "1234567890"])
def test_refuses_weak_passwords(password):
    assert not is_strong(password)
`,
    buggy: `def is_strong(password):
    """At least 8 characters, with a letter and a digit."""
    return any(char.isalpha() for char in password) and any(char.isdigit() for char in password)
`,
    code: `def is_strong(password):
    """At least 8 characters, with a letter and a digit."""
    return (
        len(password) >= 8
        and any(char.isalpha() for char in password)
        and any(char.isdigit() for char in password)
    )
`,
  },
  failure: {
    test_name: "test_refuses_weak_passwords[abc1234]",
    message: "assert not True",
    traceback: '    assert not is_strong("abc1234")\nE   assert not True',
  },
  plain: "The password abc1234 has only 7 characters, but the code accepts it.",
  cause: "The code does not check the length. The first criterion asks for at least 8 characters.",
  cases: [
    ["Password of 8 characters", "boundary", '"cairo202"', ["Check the password"], "Accepted"],
    ["Password without digits", "validation", '"onlyletters"', ["Check the password"], "Refused"],
  ],
};

const orders = {
  story: {
    key: "SHOP-21",
    title: "Export my orders",
    description: "As a customer, I want to download my orders.",
    acceptance_criteria: [],
    priority: "Low",
    story_points: null,
    status: "To Do",
  },
  skeleton: "",
  maxHeals: 3,
  cases: [],
};

export default [shipping, discount, password, orders].map((sample) => ({
  ...sample,
  cases: sample.cases.map(([title, type, input, steps, expected], index) => ({
    story_key: sample.story.key,
    id: `${sample.story.key}-TC${index + 1}`,
    title,
    type,
    input,
    steps,
    expected,
  })),
}));
