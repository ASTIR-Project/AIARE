import pandas as pd
from typing import List, Dict, Any
from langchain_core.documents import Document
from langchain_community.document_loaders import PyPDFLoader, Docx2txtLoader, TextLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
import os

class ExcelSemanticParser:
    """
    Structure-preserving semantic parser for Excel.
    Converts Excel sheets into Markdown tables and groups them into LangChain Document chunks.
    This preserves the tabular structure heavily favored by LLMs.
    """
    def __init__(self, chunk_size: int = 50):
        # Number of rows per chunk to avoid token limits while preserving context
        self.chunk_size = chunk_size

    def parse(self, file_path: str) -> List[Document]:
        documents = []
        excel_data = pd.read_excel(file_path, sheet_name=None)  # read all sheets
        
        file_name = os.path.basename(file_path)

        for sheet_name, df in excel_data.items():
            if df.empty:
                continue
                
            # Fill NaN with empty string to maintain markdown structure cleanly
            df = df.fillna("")
            
            total_rows = len(df)
            
            for i in range(0, total_rows, self.chunk_size):
                chunk_df = df.iloc[i : i + self.chunk_size]
                
                # Convert this slice to a markdown table
                md_table = chunk_df.to_markdown(index=False)
                
                # Contextual preamble adding semantic meaning
                content = f"Source Document: {file_name}\nSheet: {sheet_name}\nRows: {i} to {i + len(chunk_df)}\n\n{md_table}"
                
                doc = Document(
                    page_content=content,
                    metadata={
                        "source": file_name,
                        "sheet": sheet_name,
                        "start_row": i,
                        "end_row": i + len(chunk_df),
                        "type": "table_chunk"
                    }
                )
                documents.append(doc)
                
        return documents

def ingest_document(file_path: str, original_filename: str = None) -> List[Document]:
    """
    Router for different document types. 
    Extensible for Excel, Word, PDF, Text.
    """
    ext = file_path.lower()
    file_name = original_filename if original_filename else os.path.basename(file_path)
    
    # Excel Tabular Parser
    if ext.endswith('.xlsx') or ext.endswith('.xls'):
        parser = ExcelSemanticParser()
        docs = parser.parse(file_path)
        for i, doc in enumerate(docs):
            doc.metadata["source"] = file_name
            doc.metadata["chunk_id"] = f"chunk_{i}"
        return docs
    
    # Generic Document Loaders
    documents = []
    if ext.endswith('.pdf'):
        loader = PyPDFLoader(file_path)
        documents = loader.load()
    elif ext.endswith('.docx') or ext.endswith('.doc'):
        loader = Docx2txtLoader(file_path)
        documents = loader.load()
    elif ext.endswith('.txt'):
        loader = TextLoader(file_path, encoding='utf-8')
        documents = loader.load()
    else:
        print(f"Unsupported file type for semantic parse currently: {file_path}")
        return []

    # Hierarchical Text Splitting for non-tabular docs
    if documents:
        # 1. Parent Chunks (Massive context blocks)
        parent_splitter = RecursiveCharacterTextSplitter(
            chunk_size=2000, 
            chunk_overlap=200, 
            add_start_index=True
        )
        parent_docs = parent_splitter.split_documents(documents)
        
        # 2. Child Chunks (Precise retrieval blocks)
        child_splitter = RecursiveCharacterTextSplitter(
            chunk_size=400, 
            chunk_overlap=50, 
            add_start_index=True
        )
        
        final_docs = []
        safe_file_name = file_name.replace(" ", "_")
        for p_i, p_doc in enumerate(parent_docs):
            parent_id = f"parent_{safe_file_name}_{p_i}"
            p_doc.metadata["source"] = file_name
            p_doc.metadata["chunk_id"] = parent_id
            p_doc.metadata["type"] = "parent_chunk"
            final_docs.append(p_doc)
            
            children = child_splitter.split_documents([p_doc])
            for c_i, c_doc in enumerate(children):
                c_doc.metadata["source"] = file_name
                c_doc.metadata["chunk_id"] = f"child_{safe_file_name}_{p_i}_{c_i}"
                c_doc.metadata["parent_id"] = parent_id
                c_doc.metadata["type"] = "child_chunk"
                
                # Clarify relative start indices
                c_doc.metadata["parent_start_index"] = p_doc.metadata.get("start_index")
                c_doc.metadata["child_start_index"] = c_doc.metadata.get("start_index")
                
                final_docs.append(c_doc)
                
        return final_docs
        
    return []

