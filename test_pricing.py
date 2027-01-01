import unittest
from decimal import Decimal, localcontext

from pricing import estimate


class EstimateTests(unittest.TestCase):
    def test_astra_reference(self):
        usage = {
            'input_tokens': 3398,
            'output_tokens': 5030,
            'input_tokens_details': {
                'cached_tokens': 0,
                'cache_write_tokens': 3395,
                'cache_write_tokens_details': {
                    'ttl_30m_tokens': 3395,
                    'ttl_12h_tokens': 0,
                },
            },
        }
        result = estimate('gpt-6.3-astra', usage)
        self.assertIsInstance(result, Decimal)
        self.assertEqual(result, Decimal('0.117587'))

    def test_mixed_ttls_and_cached_hits(self):
        usage = {
            'input_tokens': 170,
            'output_tokens': 5,
            'input_tokens_details': {
                'cached_tokens': 20,
                'cache_write_tokens': 50,
                'cache_write_tokens_details': {
                    'ttl_30m_tokens': 40,
                    'ttl_12h_tokens': 10,
                },
            },
        }
        # (100 * 1 + 20 * .05 + 5 * 5 + 40 * 1.25 + 10 * 2.5) / 1e6
        self.assertEqual(estimate('gpt-6.2-sol', usage), Decimal('0.000201'))

    def test_all_model_rates(self):
        rates = {
            'gpt-6.3-astra': ('4', '.2', '20', '5', '10'),
            'gpt-6.2-sol': ('1', '.05', '5', '1.25', '2.5'),
            'gpt-6.1-terra': ('.5', '.025', '2.5', '.625', '1.25'),
            'gpt-6-luna': ('.05', '.005', '.25', '.0625', '.125'),
            'gpt-5.4-mini': ('.375', '.0375', '2.25', None, None),
        }
        million = 1_000_000
        for model, expected in rates.items():
            for index, rate in enumerate(expected):
                if rate is None:
                    continue
                with self.subTest(model=model, rate_index=index):
                    usage = {'input_tokens': million, 'output_tokens': 0}
                    if index == 1:
                        usage['input_tokens_details'] = {'cached_tokens': million}
                    elif index == 2:
                        usage = {'input_tokens': 0, 'output_tokens': million}
                    elif index in (3, 4):
                        ttl = 'ttl_30m_tokens' if index == 3 else 'ttl_12h_tokens'
                        usage['input_tokens_details'] = {
                            'cache_write_tokens': million,
                            'cache_write_tokens_details': {ttl: million},
                        }
                    self.assertEqual(estimate(model, usage), Decimal(rate))

    def test_date_suffix(self):
        usage = {'input_tokens': 100, 'output_tokens': 20}
        self.assertEqual(estimate('gpt-6.3-astra-2026-01-15', usage),
                         estimate('gpt-6.3-astra', usage))

    def test_unknown_models(self):
        usage = {'input_tokens': 1, 'output_tokens': 1}
        for model in ('unknown', '', 'unknown-2026-01-01',
                      'gpt-6.3-astra-2026-1-01',
                      'gpt-6.3-astra-2026-01-01-extra',
                      'gpt-6.3-astra-2026-01-01-2026-02-02'):
            with self.subTest(model=model):
                with self.assertRaises(KeyError):
                    estimate(model, usage)

    def test_cached_hits_replace_fresh_input(self):
        usage = {
            'input_tokens': 20,
            'output_tokens': 2,
            'input_tokens_details': {'cached_tokens': 10},
        }
        self.assertEqual(estimate('gpt-5.4-mini', usage),
                         Decimal('0.000008625'))

    def test_reasoning_not_double_counted(self):
        usage = {
            'input_tokens': 0,
            'output_tokens': 100,
            'output_tokens_details': {'reasoning_tokens': 75},
        }
        self.assertEqual(estimate('gpt-6.3-astra', usage), Decimal('0.002'))

    def test_zero_usage(self):
        usage = {'input_tokens': 0, 'output_tokens': 0}
        self.assertEqual(estimate('gpt-6-luna', usage), Decimal('0'))

    def test_optional_write_total_inferred_from_breakdown(self):
        usage = {
            'input_tokens': 4,
            'output_tokens': 0,
            'input_tokens_details': {
                'cache_write_tokens_details': {'ttl_12h_tokens': 4},
            },
        }
        self.assertEqual(estimate('gpt-6.1-terra', usage), Decimal('0.000005'))

    def test_mini_allows_zero_writes(self):
        usage = {
            'input_tokens': 1,
            'output_tokens': 0,
            'input_tokens_details': {
                'cache_write_tokens': 0,
                'cache_write_tokens_details': {
                    'ttl_30m_tokens': 0,
                    'ttl_12h_tokens': 0,
                },
            },
        }
        self.assertEqual(estimate('gpt-5.4-mini', usage), Decimal('0.000000375'))

    def test_mini_rejects_writes(self):
        for ttl in ('ttl_30m_tokens', 'ttl_12h_tokens'):
            with self.subTest(ttl=ttl):
                usage = {
                    'input_tokens': 1,
                    'output_tokens': 0,
                    'input_tokens_details': {
                        'cache_write_tokens': 1,
                        'cache_write_tokens_details': {ttl: 1},
                    },
                }
                with self.assertRaises(ValueError):
                    estimate('gpt-5.4-mini', usage)

    def test_invalid_counts(self):
        fields = ('input_tokens', 'output_tokens', 'cached_tokens',
                  'cache_write_tokens', 'ttl_30m_tokens', 'ttl_12h_tokens')
        for field in fields:
            for value in (-1, 1.5, 1.0, '1', True, False, None, Decimal('1')):
                with self.subTest(field=field, value=value):
                    write_details = {'ttl_30m_tokens': 1, 'ttl_12h_tokens': 1}
                    details = {
                        'cached_tokens': 1,
                        'cache_write_tokens': 2,
                        'cache_write_tokens_details': write_details,
                    }
                    usage = {
                        'input_tokens': 10,
                        'output_tokens': 5,
                        'input_tokens_details': details,
                    }
                    if field in usage:
                        usage[field] = value
                    elif field in details:
                        details[field] = value
                    else:
                        write_details[field] = value
                    with self.assertRaises(ValueError):
                        estimate('gpt-6.3-astra', usage)

    def test_inconsistent_counts(self):
        cases = [
            {'cached_tokens': 11},
            {'cache_write_tokens': 1},
            {'cache_write_tokens': 0,
             'cache_write_tokens_details': {'ttl_30m_tokens': 1}},
            {'cache_write_tokens': 3,
             'cache_write_tokens_details': {'ttl_30m_tokens': 1,
                                            'ttl_12h_tokens': 1}},
            {'cache_write_tokens': 11,
             'cache_write_tokens_details': {'ttl_12h_tokens': 11}},
            {'cached_tokens': 6, 'cache_write_tokens': 5,
             'cache_write_tokens_details': {'ttl_30m_tokens': 5}},
        ]
        for details in cases:
            with self.subTest(details=details):
                usage = {'input_tokens': 10, 'output_tokens': 0,
                         'input_tokens_details': details}
                with self.assertRaises(ValueError):
                    estimate('gpt-6.3-astra', usage)

    def test_unknown_write_ttl(self):
        for count in (0, 1):
            with self.subTest(count=count):
                usage = {
                    'input_tokens': 10,
                    'output_tokens': 0,
                    'input_tokens_details': {
                        'cache_write_tokens': count,
                        'cache_write_tokens_details': {'ttl_1h_tokens': count},
                    },
                }
                with self.assertRaises(ValueError):
                    estimate('gpt-6.2-sol', usage)

    def test_missing_fields_and_invalid_structures(self):
        cases = [
            None,
            [],
            {},
            {'input_tokens': 1},
            {'output_tokens': 1},
            {'input_tokens': 1, 'output_tokens': 1, 'input_tokens_details': None},
            {'input_tokens': 1, 'output_tokens': 1, 'input_tokens_details': []},
            {'input_tokens': 1, 'output_tokens': 1,
             'input_tokens_details': {'cache_write_tokens_details': None}},
            {'input_tokens': 1, 'output_tokens': 1,
             'input_tokens_details': {'cache_write_tokens_details': []}},
        ]
        for usage in cases:
            with self.subTest(usage=usage):
                with self.assertRaises(ValueError):
                    estimate('gpt-6.3-astra', usage)

    def test_exact_under_low_decimal_precision(self):
        usage = {'input_tokens': 1234567, 'output_tokens': 7654321}
        with localcontext() as context:
            context.prec = 3
            result = estimate('gpt-6-luna', usage)
        self.assertEqual(result, Decimal('1.9753086'))
