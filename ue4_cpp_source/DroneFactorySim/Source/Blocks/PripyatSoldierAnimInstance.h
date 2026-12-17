#pragma once

#include "CoreMinimal.h"
#include "Animation/AnimInstance.h"
#include "Animation/AnimInstanceProxy.h"
#include "PripyatSoldierAnimInstance.generated.h"

class UAnimSequence;

struct FPripyatSoldierAnimProxy : public FAnimInstanceProxy
{
public:
	FPripyatSoldierAnimProxy() = default;
	explicit FPripyatSoldierAnimProxy(UAnimInstance* InAnimInstance)
		: FAnimInstanceProxy(InAnimInstance)
	{
	}

	virtual void Initialize(UAnimInstance* InAnimInstance) override;
	virtual void PreUpdate(UAnimInstance* InAnimInstance, float DeltaSeconds) override;
	virtual bool Evaluate(FPoseContext& Output) override;

private:
	void RebuildBoneCache(const FBoneContainer& InRequiredBones);

	const UAnimSequence* EvalBaseSeq = nullptr;
	const UAnimSequence* EvalPrevBaseSeq = nullptr;
	const UAnimSequence* EvalUpperSeq = nullptr;
	const UAnimSequence* EvalCarryGripSeq = nullptr;

	float EvalBaseTime = 0.f;
	float EvalPrevBaseTime = 0.f;
	float EvalBaseBlendAlpha = 1.f;

	float EvalUpperTime = 0.f;
	float EvalUpperWeight = 0.f;
	float EvalRifleGripWeight = 0.f;

	float EvalAimPitchDeg = 0.f;
	float EvalLookYawDeg = 0.f;
	bool bEvalFullDetailLod = true;

	int32 CachedNumBones = 0;
	TArray<float> UpperBodyWeights;
	TArray<float> ArmsOnlyWeights;
	TArray<float> WorkingWeights;

	FCompactPoseBoneIndex Spine01Idx{INDEX_NONE};
	FCompactPoseBoneIndex Spine02Idx{INDEX_NONE};
	FCompactPoseBoneIndex Spine03Idx{INDEX_NONE};
	FCompactPoseBoneIndex NeckIdx{INDEX_NONE};
	FCompactPoseBoneIndex HeadIdx{INDEX_NONE};
};

UCLASS()
class BLOCKS_API UPripyatSoldierAnimInstance : public UAnimInstance
{
	GENERATED_BODY()

public:
	UPripyatSoldierAnimInstance(const FObjectInitializer& ObjectInitializer);

	void SetBaseClip(UAnimSequence* Seq, bool bLoop, float PlayRate = 1.f, float BlendDur = 0.18f, float StartTime = -1.f);
	void PlayUpperOverlay(UAnimSequence* Seq, bool bLoop, float PlayRate = 1.f, float Weight = 0.92f, float BlendInS = 0.08f, float BlendOutS = 0.18f);
	void ClearUpperOverlay(float BlendOutS = 0.18f);
	void SetAimAndLod(float InAimPitchDeg, float InLookYawDeg, bool bInFullDetailLod);
	void SetFallbackAndGripClips(UAnimSequence* InFallbackIdle, UAnimSequence* InCarryGrip);
	void SetRifleGripCarry(bool bEnable, float Weight = 0.76f);

	void AdvanceStateForProxy(float DeltaSeconds);

protected:
	virtual void NativeInitializeAnimation() override;
	virtual FAnimInstanceProxy* CreateAnimInstanceProxy() override;
	virtual void DestroyAnimInstanceProxy(FAnimInstanceProxy* InProxy) override;

private:
	friend struct FPripyatSoldierAnimProxy;

	UPROPERTY(Transient)
	UAnimSequence* BaseSeq = nullptr;

	UPROPERTY(Transient)
	UAnimSequence* PrevBaseSeq = nullptr;

	UPROPERTY(Transient)
	UAnimSequence* UpperSeq = nullptr;

	UPROPERTY(Transient)
	UAnimSequence* FallbackIdleSeq = nullptr;

	UPROPERTY(Transient)
	UAnimSequence* CarryGripSeq = nullptr;

	bool bHoldRifleGrip = false;
	float RifleGripWeight = 0.76f;

	float BaseTime = 0.f;
	bool bBaseLoop = true;
	float BasePlayRate = 1.f;

	float PrevBaseTime = 0.f;
	bool bPrevBaseLoop = true;
	float PrevBasePlayRate = 1.f;

	float BaseBlendAlpha = 1.f;
	float BaseBlendDur = 0.18f;

	float UpperTime = 0.f;
	bool bUpperLoop = false;
	float UpperPlayRate = 1.f;
	float UpperWeight = 0.f;
	float UpperTargetWeight = 0.f;
	float UpperBlendInS = 0.08f;
	float UpperBlendOutS = 0.18f;

	float AimPitchDeg = 0.f;
	float LookYawDeg = 0.f;
	bool bFullDetailLod = true;
};
