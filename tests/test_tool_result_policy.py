"""Model-visible budgets preserve JSON, binary content, metadata and prefixes."""
import unittest
from pydantic_ai import BinaryContent, ToolReturn
from agent.runtime.ToolResultPolicy import limitResult, normalizeResult, serialize
from agent.providers.ModelConfig import ModelDefinition, parseContextSize


class ToolResultPolicyTest(unittest.TestCase):
    def test_unicode_boundaries(self):
        for size in (19999,20000,20001):
            result=limitResult('界😀'*size)
            self.assertEqual(len(result['content']),20000 if size*2>20000 else size*2)
            self.assertEqual(result['content'],('界😀'*size)[:20000])
            self.assertTrue(result['truncated'])
        self.assertFalse(limitResult('x'*20000)['truncated'])

    def test_structured_prefix_preserves_identifiers_and_source(self):
        original={'topic_id':42,'posts':[{'post_number':7,'content':'界"\\\n'*30000},{'post_number':8}]}
        result=limitResult(original)
        self.assertTrue(result['truncated'])
        self.assertLessEqual(len(serialize(result['content'])),20000)
        self.assertEqual(result['content']['topic_id'],42)
        self.assertEqual(len(result['content']['posts']),1)
        self.assertTrue(original['posts'][0]['content'].startswith(result['content']['posts'][0]['content']))
        self.assertEqual(len(original['posts']),2)

    def test_long_keys_and_small_primitive_budget(self):
        for value in ({'x'*30000:1},{'x'*19991:1234567890},[True]*30000):
            result=limitResult(value)
            self.assertLessEqual(len(serialize(result['content'])),20000)

    def test_tool_return_keeps_binary_metadata_and_one_text_budget(self):
        image=BinaryContent(data=b'png',media_type='image/png')
        original=ToolReturn(return_value='a'*19000,content=['b'*19000,image],metadata={'image':'keep'})
        result=normalizeResult(original)
        self.assertTrue(result.return_value['truncated'])
        self.assertLessEqual(len(serialize(result.return_value['content'])),20000)
        self.assertEqual(result.content,[image]);self.assertEqual(result.metadata,{**original.metadata,"truncated":True})
        self.assertEqual(original.return_value,'a'*19000)
        self.assertEqual(normalizeResult(result).return_value,result.return_value)


class ContextSizeTest(unittest.TestCase):
    def test_decimal_counts_and_defaults(self):
        self.assertEqual(parseContextSize(' 1m '),1000000)
        self.assertEqual(parseContextSize('28.8K'),28800)
        self.assertEqual(ModelDefinition(context_size='32K',max_tokens=8192).compaction_threshold,28800)
        self.assertEqual(ModelDefinition().compaction_threshold,900000)
        self.assertEqual(ModelDefinition().max_tokens,50000)
        self.assertEqual(ModelDefinition(max_tokens="50K").max_tokens,50000)
        self.assertEqual(ModelDefinition(max_tokens=8192).max_tokens,8192)
        with self.assertRaises(ValueError):ModelDefinition(context_size="32K")

    def test_invalid_and_cross_field_counts(self):
        for value in (True,1.5,'NaN','1.1','1.1M',0,'',None):
            with self.assertRaises(ValueError):parseContextSize(value)
        with self.assertRaises(ValueError):ModelDefinition(context_size='32K',compaction_threshold='33K')
        with self.assertRaises(ValueError):ModelDefinition(context_size='32K',max_tokens=32768)
