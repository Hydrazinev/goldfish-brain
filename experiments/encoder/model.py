"""Train the existing encoder's Gemm + final BN, with its convolutional prefix frozen.

No new randomly initialized encoder is substituted for pretrained weights. ONNX Runtime
computes the frozen features; PyTorch updates the actual original embedding parameters.
"""
from __future__ import annotations

import copy
from pathlib import Path

import cv2
import numpy as np
import onnx
from onnx import helper,numpy_helper
import onnxruntime as ort
import torch
from torch import nn
from torch.nn import functional as F


def specification(path):
    graph=onnx.load(str(path))
    gemm,norm=graph.graph.node[-2:]
    if gemm.op_type!='Gemm' or norm.op_type!='BatchNormalization' or norm.input[0]!=gemm.output[0]:
        raise ValueError('Expected an encoder ending in Gemm + BatchNormalization.')
    attrs={a.name:helper.get_attribute_value(a) for a in gemm.attribute}
    if attrs.get('transB',0)!=1 or attrs.get('transA',0)!=0 or attrs.get('alpha',1)!=1 or attrs.get('beta',1)!=1:
        raise ValueError('Unsupported Gemm layout; refusing to guess pretrained weight orientation.')
    values={t.name:numpy_helper.to_array(t).copy() for t in graph.graph.initializer}
    if len(gemm.input)!=3 or len(norm.input)!=5:raise ValueError('Embedding parameters are incomplete.')
    weight,bias=(values[n] for n in gemm.input[1:])
    if weight.ndim!=2 or bias.shape!=(weight.shape[0],):raise ValueError('Invalid embedding layer dimensions.')
    epsilon=next((helper.get_attribute_value(a) for a in norm.attribute if a.name=='epsilon'),1e-5)
    return graph,gemm,norm,values,float(epsilon)


class EmbeddingTail(nn.Module):
    def __init__(self,weight,bias,scale,offset,mean,var,eps):
        super().__init__()
        self.linear=nn.Linear(weight.shape[1],weight.shape[0])
        self.norm=nn.BatchNorm1d(weight.shape[0],eps=eps)
        with torch.no_grad():
            for tensor,array in ((self.linear.weight,weight),(self.linear.bias,bias),
                (self.norm.weight,scale),(self.norm.bias,offset),(self.norm.running_mean,mean),(self.norm.running_var,var)):
                tensor.copy_(torch.from_numpy(array.copy()))
        self.norm.eval()

    def train(self,mode=True):
        super().train(mode)
        self.norm.eval()  # Preserve pretrained running statistics, even for small/last batches.
        return self

    def forward(self,x):return self.norm(self.linear(x))

    @classmethod
    def from_onnx(cls,path):
        _,gemm,norm,v,eps=specification(path)
        return cls(v[gemm.input[1]],v[gemm.input[2]],*(v[n] for n in norm.input[1:]),eps)


class FrozenPrefix:
    def __init__(self,path,threads=2):
        graph,gemm,_,v,_=specification(path)
        feature_dim=v[gemm.input[1]].shape[1]
        graph.graph.output.append(helper.make_tensor_value_info(gemm.input[0],onnx.TensorProto.FLOAT,['batch',feature_dim]))
        # Original export declares batch=1 on its output despite a dynamic input.
        for output in graph.graph.output:
            output.type.tensor_type.shape.dim[0].ClearField('dim_value')
            output.type.tensor_type.shape.dim[0].dim_param='batch'
        ort.disable_telemetry_events()
        opts=ort.SessionOptions();opts.intra_op_num_threads=threads;opts.inter_op_num_threads=1
        self.session=ort.InferenceSession(graph.SerializeToString(),sess_options=opts,providers=['CPUExecutionProvider'])
        self.input=self.session.get_inputs()[0].name
        self.outputs=[gemm.input[0],graph.graph.output[0].name]

    def __call__(self,images):
        features,embeddings=self.session.run(self.outputs,{self.input:images})
        return features.astype(np.float32),embeddings.astype(np.float32)


class ArcFace(nn.Module):
    """Additive angular-margin softmax (Deng et al., CVPR 2019)."""
    def __init__(self,centres,margin=.2,scale=32.):
        super().__init__();self.weight=nn.Parameter(F.normalize(centres.clone(),dim=1))
        self.margin=margin;self.scale=scale

    def forward(self,embeddings,labels=None):
        cosine=F.linear(F.normalize(embeddings,dim=1),F.normalize(self.weight,dim=1)).clamp(-1+1e-6,1-1e-6)
        if labels is None:return self.scale*cosine
        angles=torch.acos(cosine)
        target=torch.cos(angles+self.margin)
        # Monotonic correction beyond pi-margin, as in the published ArcFace implementation.
        threshold=float(np.cos(np.pi-self.margin));correction=float(np.sin(np.pi-self.margin)*self.margin)
        target=torch.where(cosine>threshold,target,cosine-correction)
        mask=F.one_hot(labels,num_classes=self.weight.shape[0]).to(cosine.dtype)
        return self.scale*(cosine*(1-mask)+target*mask)


def input_blob(crops):
    rgb=np.stack([cv2.cvtColor(c,cv2.COLOR_BGR2RGB) for c in crops]).astype(np.float32)
    return np.ascontiguousarray(((rgb-127.5)/127.5).transpose(0,3,1,2))


def perturb(crop,seed):
    rng=np.random.default_rng(seed);image=crop.copy()
    if rng.random()<.5:image=cv2.flip(image,1)
    small=int(rng.integers(48,105))
    image=cv2.resize(cv2.resize(image,(small,small),interpolation=cv2.INTER_AREA),(112,112))
    if rng.random()<.5:image=cv2.GaussianBlur(image,(3,3),float(rng.uniform(.2,.8)))
    return np.clip(image.astype(np.float32)*rng.uniform(.75,1.15)+rng.uniform(-8,8),0,255).astype(np.uint8)


def tv_perturb(crop,seed):
    """Stronger training-only perturbations; they do not manufacture real scene labels."""
    rng=np.random.default_rng(seed);image=crop.copy()
    if rng.random()<.5:image=cv2.flip(image,1)
    side=int(rng.integers(20,81))
    image=cv2.resize(cv2.resize(image,(side,side),interpolation=cv2.INTER_AREA),(112,112))
    kernel=np.zeros((5,5),np.float32);kernel[2,:]=.2
    image=cv2.filter2D(image,-1,kernel) if rng.random()<.5 else cv2.GaussianBlur(image,(5,5),float(rng.uniform(.3,1.2)))
    image=np.clip(image.astype(np.float32)*rng.uniform(.3,1.15)+rng.normal(0,rng.uniform(1,6),image.shape),0,255).astype(np.uint8)
    if rng.random()<.25:
        x,y=rng.integers(10,80,size=2);image[y:y+16,x:x+22]=rng.integers(0,100)
    ok,raw=cv2.imencode('.jpg',image,[cv2.IMWRITE_JPEG_QUALITY,int(rng.integers(25,86))])
    return cv2.imdecode(raw,cv2.IMREAD_COLOR) if ok else image


def validation_view(crop,condition):
    """Fixed stress views of separate validation sources; always reported as synthetic."""
    if condition=='clean':return crop.copy()
    if condition=='dark':
        return np.clip(255*(crop.astype(np.float32)/255)**2.2,0,255).astype(np.uint8)
    if condition=='compressed':
        image=cv2.resize(cv2.resize(crop,(36,36),interpolation=cv2.INTER_AREA),(112,112))
        ok,raw=cv2.imencode('.jpg',image,[cv2.IMWRITE_JPEG_QUALITY,18])
        return cv2.imdecode(raw,cv2.IMREAD_COLOR) if ok else image
    if condition=='shifted':
        transform=cv2.getRotationMatrix2D((56,56),8,1);transform[:,2]+=[5,-4]
        return cv2.warpAffine(crop,transform,(112,112),borderMode=cv2.BORDER_REFLECT_101)
    raise ValueError('Unknown validation condition.')


def export_tail(base,tail,path):
    graph,gemm,norm,_,_=specification(base)
    values={gemm.input[1]:tail.linear.weight,gemm.input[2]:tail.linear.bias,
        norm.input[1]:tail.norm.weight,norm.input[2]:tail.norm.bias,
        norm.input[3]:tail.norm.running_mean,norm.input[4]:tail.norm.running_var}
    for i,t in enumerate(graph.graph.initializer):
        if t.name in values:graph.graph.initializer[i].CopyFrom(numpy_helper.from_array(values[t.name].detach().cpu().numpy().copy(),t.name))
    onnx.checker.check_model(graph)
    onnx.save(graph,str(path))


def choose_device(requested):
    if requested=='auto':return 'mps' if torch.backends.mps.is_available() else 'cpu'
    if requested=='mps' and not torch.backends.mps.is_available():raise ValueError('MPS is unavailable; choose CPU.')
    return requested
